// Python Workspace Panel: runs a Python script in a persistent IPython terminal and shows its
// variables in a view, like the MATLAB workspace.
//
// Flow: the run button starts python/runner.py as the process of a terminal (output appears there).
// After every executed cell the runner writes a JSON summary of the user variables to a vars file;
// this extension watches the file and sends its content to the webview "Variables".
// Further runs type  %wsrun "<script>"  into the same terminal, so the variables persist.
// There is one shared session and, on request, one dedicated session per script; the view shows
// the session of the last run or of the terminal selected last.
'use strict';

const vscode = require( 'vscode' );
const crypto = require( 'crypto' );
const fs     = require( 'fs' );
const os     = require( 'os' );
const path   = require( 'path' );

const viewId       = 'workspacePanel.variables';
const viewTitle    = 'Variables';
const termName     = 'Python Workspace';
const pollInterval = 250;                                  // [ms] polling interval of the vars file
const clickPause   = 500;                                  // [ms] a second click within this time is ignored (double click)
const varsDirName  = 'vscode-workspace-panel';             // folder of the vars files in the temporary directory

const sharedKey    = '';                                   // key of the shared session; dedicated sessions: path of the script
const sessions     = new Map( );                           // key -> { key, label, title, term, varsFilePath, data, isBusy }
const startingKeys = new Set( );                           // sessions being started (wait for the Python extension)
const lastRunTimes = new Map( );                           // key -> [ms] time of the last accepted click on the run button
let   lastFileId   = 0;                                    // makes the names of the vars files unique
let   varsProvider = null;                                 // VarsViewProvider


function activate( context ) {
    varsProvider = new VarsViewProvider( );
    context.subscriptions.push(
        vscode.window.registerWebviewViewProvider( viewId, varsProvider ),
        vscode.commands.registerCommand( 'workspacePanel.run'         , ( uri ) => runScript( context, uri, false ) ),
        vscode.commands.registerCommand( 'workspacePanel.runDedicated', ( uri ) => runScript( context, uri, true  ) ),
        vscode.commands.registerCommand( 'workspacePanel.clear'       , clearWorkspace ),
        vscode.window.onDidCloseTerminal       ( onTerminalClosed   ),
        vscode.window.onDidChangeActiveTerminal( onTerminalSelected ),
    );
    removeOldFiles( );
    return;
}


function deactivate( ) {
    for ( const session of [ ...sessions.values( ) ] ) {
        endSession( session );
    }
    return;
}


// ---------------------------------------------------------------------------------------------
// Commands

async function runScript( context, uri, isDedicated ) {
    const editor    = vscode.window.activeTextEditor;
    const scriptUri = ( uri instanceof vscode.Uri ) ? uri : ( editor ? editor.document.uri : null );    // button or command palette
    const key       = ( isDedicated && scriptUri !== null ) ? scriptUri.fsPath : sharedKey;
    if ( startingKeys.has( key ) || Date.now( ) - ( lastRunTimes.get( key ) || 0 ) < clickPause ) {
        return;                                            // double click: do not start a second terminal or run
    }
    lastRunTimes.set( key, Date.now( ) );
    startingKeys.add( key );
    try {
        await runScriptInSession( context, uri, key );
    } finally {
        startingKeys.delete( key );
    }
    return;
}


async function runScriptInSession( context, uri, key ) {
    const doc = await getScriptDocument( uri );
    if ( doc === null ) {
        vscode.window.showWarningMessage( 'Run in Workspace: open a saved Python file first.' );
        return;
    }
    if ( doc.isDirty ) {
        await doc.save( );                                 // like MATLAB: always run the saved file
    }

    const session = sessions.get( key );
    if ( isSessionAlive( session ) ) {
        session.isBusy = true;
        varsProvider.show( session );
        session.term.sendText( `%wsrun "${ toPosixPath( doc.uri.fsPath ) }"` );
        session.term.show( true );
        return;
    }
    if ( session !== undefined ) {                         // IPython has ended, but its terminal is still open
        endSession( session );
        session.term.dispose( );
    }
    await startSession( context, doc.uri, key );
    return;
}


function clearWorkspace( ) {
    const session = varsProvider.session;                  // the session shown in the table
    if ( isSessionAlive( session ) ) {
        session.term.sendText( '%reset -f' );              // the runner then writes an empty summary
    }
    return;
}


// ---------------------------------------------------------------------------------------------
// Session: one IPython terminal and its vars file

async function startSession( context, scriptUri, key ) {
    const scriptPath   = scriptUri.fsPath;
    const wsFolder     = vscode.workspace.getWorkspaceFolder( scriptUri );
    const rootDir      = wsFolder ? wsFolder.uri.fsPath : path.dirname( scriptPath );
    const pythonPath   = await getPythonPath( scriptUri );
    const runnerPath   = context.asAbsolutePath( path.join( 'python', 'runner.py' ) );
    const varsDir      = path.join( os.tmpdir( ), varsDirName );
    lastFileId         = Math.max( Date.now( ), lastFileId + 1 );
    const varsFilePath = path.join( varsDir, `vars-${ process.pid }-${ lastFileId }.json` );
    const label        = ( key === sharedKey ) ? termName : `${ path.basename( scriptPath ) } (Workspace)`;
    fs.mkdirSync( varsDir, { recursive: true } );
    removeOldFiles( );

    const term = vscode.window.createTerminal( {
        name        : label,
        shellPath   : pythonPath,
        shellArgs   : [ runnerPath, varsFilePath, rootDir, scriptPath ].map( toPosixPath ),
        cwd         : rootDir,                             // as "Run Python File" of the Python extension
        env         : getCondaEnv( pythonPath ),           // undefined for non-conda interpreters
        iconPath    : new vscode.ThemeIcon( 'variable-group' ),
        isTransient : true,                                // not restored after a window reload
        hideFromUser: true,                                // until show( ) below; keeps the Python extension from typing
    } );                                                   // "conda activate ..." into the IPython prompt
    const title   = ( key === sharedKey ) ? viewTitle : `${ viewTitle } – ${ path.basename( scriptPath ) }`;
    const session = { key, label, title, term, varsFilePath, data: { vars: [ ] }, isBusy: true };
    sessions.set( key, session );
    fs.watchFile( varsFilePath, { interval: pollInterval }, ( curr ) => {
        if ( curr.mtimeMs > 0 ) {                          // 0: file deleted
            readVarsFile( session );
        }
    } );
    varsProvider.show( session );
    term.show( true );                                     // true: keep the focus in the editor
    return;
}


function endSession( session ) {
    fs.unwatchFile( session.varsFilePath );
    for ( const filePath of [ session.varsFilePath, toSiblingPath( session.varsFilePath, '.tmp' ), toSiblingPath( session.varsFilePath, '.crash.txt' ) ] ) {
        fs.rm( filePath, { force: true }, ( ) => { } );
    }
    sessions.delete( session.key );
    if ( varsProvider.session === session ) {              // show the selected terminal, else the newest session
        const others = [ ...sessions.values( ) ];
        varsProvider.show( getSessionOf( vscode.window.activeTerminal ) || others[ others.length - 1 ] || null );
    }
    return;
}


function removeOldFiles( ) {
    // endSession cannot delete files that Python still holds open (Windows), and does not run when
    // VS Code is killed. Delete them later: files of this window without a session and files of
    // windows that no longer exist. Files of other open windows stay.
    const varsDir = path.join( os.tmpdir( ), varsDirName );
    const liveIds = [ ...sessions.values( ) ].map( ( session ) => path.basename( session.varsFilePath, '.json' ) );
    let   names   = [ ];
    try {
        names = fs.readdirSync( varsDir );
    } catch ( err ) {
        return;                                            // no folder yet
    }
    for ( const name of names ) {
        const match = /^vars-(\d+)-\d+\./.exec( name );    // vars-<pid of the extension host>-<time>.*
        if ( match === null ) {
            continue;
        }
        const pid   = Number( match[ 1 ] );
        const isOld = ( pid === process.pid ) ? !liveIds.includes( name.split( '.' )[ 0 ] ) : !isProcessAlive( pid );
        if ( isOld ) {
            fs.rm( path.join( varsDir, name ), { force: true }, ( ) => { } );
        }
    }
    return;
}


function isProcessAlive( pid ) {
    try {
        process.kill( pid, 0 );                            // signal 0: only checks whether the process exists
        return true;
    } catch ( err ) {
        return err.code !== 'ESRCH';                       // EPERM: exists, but belongs to another user
    }
}


function onTerminalClosed( term ) {
    const session = getSessionOf( term );
    if ( session === undefined ) {
        return;
    }
    const exitCode  = term.exitStatus ? term.exitStatus.code : undefined;    // undefined: closed by the user
    let   crashText = '';
    try {
        crashText = fs.readFileSync( toSiblingPath( session.varsFilePath, '.crash.txt' ), 'utf8' ).trim( );
    } catch ( err ) {
        crashText = '';                                    // no crash log
    }
    endSession( session );
    if ( exitCode !== undefined && exitCode !== 0 ) {
        reportCrash( session.label, exitCode, crashText );
    }
    return;
}


function onTerminalSelected( term ) {
    const session = getSessionOf( term );
    if ( session !== undefined && session !== varsProvider.session ) {      // other terminals: the table stays
        varsProvider.show( session );
    }
    return;
}


async function reportCrash( label, exitCode, crashText ) {
    // Hard crashes (e.g. a DLL conflict) end Python without a traceback, and the terminal closes;
    // the runner's faulthandler wrote the Python stack to the crash log.
    const codeStr = ( exitCode > 255 || exitCode < 0 ) ? '0x' + ( exitCode >>> 0 ).toString( 16 ).toUpperCase( ) : String( exitCode );
    const message = `${ label }: the Python process ended with exit code ${ codeStr }.`;
    const choice  = crashText
                  ? await vscode.window.showErrorMessage( message, 'Show Details' )
                  : await vscode.window.showErrorMessage( message );
    if ( choice === 'Show Details' ) {
        const doc = await vscode.workspace.openTextDocument( { content: `${ message }\n\n${ crashText }\n` } );
        await vscode.window.showTextDocument( doc );
    }
    return;
}


function isSessionAlive( session ) {
    return Boolean( session ) && session.term.exitStatus === undefined;
}


function getSessionOf( term ) {
    return [ ...sessions.values( ) ].find( ( session ) => session.term === term );      // undefined: not our terminal
}


function readVarsFile( session ) {
    fs.readFile( session.varsFilePath, 'utf8', ( err, text ) => {
        if ( err || sessions.get( session.key ) !== session ) {
            return;                                        // missing file or file of an ended session
        }
        try {
            session.data   = JSON.parse( text );
            session.isBusy = false;
        } catch ( parseErr ) {
            console.warn( `[workspace panel] unreadable vars file: ${ parseErr }` );
            return;
        }
        if ( varsProvider.session === session ) {
            varsProvider.post( );
        }
    } );
    return;
}


// ---------------------------------------------------------------------------------------------
// Helpers

async function getScriptDocument( uri ) {
    let doc = null;
    if ( uri instanceof vscode.Uri ) {                     // from the editor title button
        doc = await vscode.workspace.openTextDocument( uri );
    } else if ( vscode.window.activeTextEditor ) {         // from the command palette
        doc = vscode.window.activeTextEditor.document;
    }
    if ( doc === null || doc.isUntitled || doc.uri.scheme !== 'file' ) {
        return null;
    }
    return doc;
}


async function getPythonPath( resource ) {
    const configured = vscode.workspace.getConfiguration( 'workspacePanel', resource ).get( 'pythonPath' );
    if ( configured ) {
        return configured;
    }
    try {                                                  // interpreter selected in the Python extension
        const pythonExt = vscode.extensions.getExtension( 'ms-python.python' );
        if ( pythonExt ) {
            const api     = pythonExt.isActive ? pythonExt.exports : await pythonExt.activate( );
            const envPath = api.environments.getActiveEnvironmentPath( resource );
            const env     = await api.environments.resolveEnvironment( envPath );
            const exePath = ( env && env.executable && env.executable.uri ) ? env.executable.uri.fsPath : envPath.path;
            if ( exePath ) {
                return exePath;
            }
        }
    } catch ( err ) {
        console.warn( `[workspace panel] Python extension API not available: ${ err }` );
    }
    return 'python';
}


function getCondaEnv( pythonPath ) {
    // Environment additions of "conda activate" for a conda interpreter. Without them, Windows may
    // load wrong DLLs (e.g. for MKL from Library\bin), and Python crashes at the first numpy matmul.
    if ( !path.isAbsolute( pythonPath ) ) {
        return undefined;
    }
    let prefix = path.dirname( pythonPath );               // Windows: <prefix>\python.exe
    if ( !fs.existsSync( path.join( prefix, 'conda-meta' ) ) ) {
        prefix = path.dirname( prefix );                   // Linux, macOS: <prefix>/bin/python
    }
    if ( !fs.existsSync( path.join( prefix, 'conda-meta' ) ) ) {
        return undefined;
    }
    const condaDirs = ( process.platform === 'win32' )
                    ? [ prefix,
                        path.join( prefix, 'Library', 'mingw-w64', 'bin' ),
                        path.join( prefix, 'Library', 'usr', 'bin' ),
                        path.join( prefix, 'Library', 'bin' ),
                        path.join( prefix, 'Scripts' ),
                        path.join( prefix, 'bin' ) ]
                    : [ path.join( prefix, 'bin' ) ];
    return {
        PATH              : [ ...condaDirs, process.env.PATH || '' ].join( path.delimiter ),
        CONDA_PREFIX      : prefix,
        CONDA_DEFAULT_ENV : path.basename( prefix ),
    };
}


function toPosixPath( filePath ) {
    return filePath.replace( /\\/g, '/' );                 // avoids backslash/quote trouble in command lines
}


function toSiblingPath( varsFilePath, suffix ) {
    return varsFilePath.replace( /\.json$/, suffix );      // vars-<pid>-<time>.json -> vars-<pid>-<time><suffix>
}


// ---------------------------------------------------------------------------------------------
// View "Variables"

class VarsViewProvider {
    constructor( ) {
        this.view    = null;                               // vscode.WebviewView, while it exists
        this.session = null;                               // session shown in the table
    }

    resolveWebviewView( webviewView ) {
        this.view                    = webviewView;
        webviewView.webview.options  = { enableScripts: true };
        webviewView.webview.html     = getWebviewHtml( crypto.randomBytes( 16 ).toString( 'hex' ) );
        webviewView.webview.onDidReceiveMessage( ( msg ) => {
            if ( msg.type === 'ready' ) {                  // sent on every (re)load of the webview
                this.post( );
            }
        } );
        webviewView.onDidDispose( ( ) => { this.view = null; } );
        return;
    }

    show( session ) {
        this.session = session;
        this.post( );
        return;
    }

    post( ) {
        if ( this.view !== null ) {
            const session   = this.session;
            this.view.title = session ? session.title : viewTitle;           // description is not visible in the side bar
            this.view.webview.postMessage( { type: 'state',
                                             data: session ? session.data   : null,
                                             busy: session ? session.isBusy : false } );
        }
        return;
    }
}


function getWebviewHtml( nonce ) {
    // Two layouts, chosen by the width of the view (CSS media query):
    // wide   (e.g. bottom panel): table Name | Value | Size | Class, horizontal scrolling if needed;
    // narrow (side bar)         : Name | Value, size and type grey in front of the value (as in the
    //                             MATLAB workspace: '6×4 float64'), long values cut with an ellipsis.
    // In both layouts a click on a row shows the full value.
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'nonce-${ nonce }'; script-src 'nonce-${ nonce }';">
<style nonce="${ nonce }">
    :root       { --grid      : color-mix(in srgb, var(--vscode-foreground) 22%, transparent);   /* lines between cells */
                  --gridHead  : color-mix(in srgb, var(--vscode-foreground) 45%, transparent);   /* line below the header */
                  --background: var(--vscode-panel-background); }                                /* wide view: usually the bottom panel */
    body        { margin: 0; padding: 0; color: var(--vscode-foreground);
                  font-family: var(--vscode-font-family); font-size: var(--vscode-font-size); }
    /* wide: width from the content (no cut values or headers); wider than the view: horizontal scrolling */
    table       { width: max-content; min-width: 100%; border-collapse: separate; border-spacing: 0; }
    th, td      { padding: 1px 8px; line-height: 20px; white-space: nowrap; text-align: left; vertical-align: top;
                  border-right: 1px solid var(--grid); border-bottom: 1px solid var(--grid); }
    th:last-child, td:last-child { border-right: none; }
    th          { position: sticky; top: 0; z-index: 2; font-weight: normal;
                  color: var(--vscode-descriptionForeground); background-color: var(--background);
                  border-bottom-color: var(--gridHead); }
    .name       { position: sticky; left: 0; z-index: 1; background-color: var(--background); }   /* stays visible when scrolling right */
    th.name     { z-index: 3; }
    td.value    { font-family: var(--vscode-editor-font-family); }
    .dim, .meta { color: var(--vscode-descriptionForeground); }
    .meta       { display: none; margin-right: 0.6em; font-family: var(--vscode-font-family); }
    .full       { display: none; white-space: pre-wrap; overflow-wrap: anywhere; }
    .matrix     { white-space: pre; overflow-wrap: normal; overflow-x: auto; }     /* keep matrix rows in one line */
    tr.expanded .short { display: none; }
    tr.expanded .full  { display: block; }
    tbody tr    { cursor: pointer; }
    tr:hover td { background-image: linear-gradient(var(--vscode-list-hoverBackground), var(--vscode-list-hoverBackground)); }
    /* functions: header row, below it the indented variables */
    .section tr:not(.sectionHead)            { display: none; }
    .section.open tr:not(.sectionHead)       { display: table-row; }
    .section td.name                         { padding-left: 24px; }
    .sectionHead td                          { border-right: none; }
    .sectionText                             { position: sticky; left: 8px; width: max-content; }       /* stays visible when scrolling right */
    .arrow::before                           { content: '▸'; display: inline-block; width: 16px; }
    .section.open .arrow::before             { content: '▾'; }
    .funcName                                { margin-right: 1em; }
    .note       { padding: 6px 8px; color: var(--vscode-descriptionForeground); }
    .busy       { font-style: italic; }

    @media (max-width: 479px) {                            /* narrow: compact layout */
        :root                { --background: var(--vscode-sideBar-background); }
        table                { width: 100%; min-width: 0; }
        .size, .class        { display: none; }
        th.value, td.value   { border-right: none; }
        .nameText            { max-width: 40vw; overflow: hidden; text-overflow: ellipsis; }
        td.value             { width: 100%; max-width: 0; overflow: hidden; text-overflow: ellipsis; }
        .meta                { display: inline; }
        tr.expanded td.value { white-space: normal; }
    }
</style>
</head>
<body>
<div id="root"></div>
<script nonce="${ nonce }">
    const vscode        = acquireVsCodeApi( );
    const rootDiv       = document.getElementById( 'root' );
    const expandedNames = new Set( );                      // rows showing their full value; kept across updates
    const openSections  = new Set( );                      // functions showing their variables; kept across updates
    const columns       = [ [ 'name', 'Name' ], [ 'value', 'Value' ], [ 'size', 'Size' ], [ 'class', 'Class' ] ];
    const scalarClasses = /^(int|float|bool|complex|str|NoneType|u?int\\d+|float\\d+|complex\\d+|bool_?)$/;

    window.addEventListener( 'message', ( event ) => {
        if ( event.data.type === 'state' ) {
            render( event.data );
        }
    } );
    vscode.postMessage( { type: 'ready' } );

    function render( state ) {
        rootDiv.replaceChildren( );
        if ( state.busy ) {
            rootDiv.append( makeElem( 'div', 'note busy', 'Running …' ) );
        }
        if ( state.data === null ) {
            rootDiv.append( makeElem( 'div', 'note', 'No Python session. Run a Python file with "Run in Workspace" in the editor title.' ) );
            return;
        }
        const vars  = state.data.vars      || [ ];
        const funcs = state.data.functions || [ ];
        if ( vars.length === 0 && funcs.length === 0 ) {
            if ( !state.busy ) {
                rootDiv.append( makeElem( 'div', 'note', 'No variables.' ) );
            }
            return;
        }
        const table   = document.createElement( 'table' );
        const tHead   = document.createElement( 'thead' );
        const tBody   = document.createElement( 'tbody' );
        const headRow = document.createElement( 'tr' );
        for ( const [ key, label ] of columns ) {
            headRow.append( makeElem( 'th', key, label ) );
        }
        tHead.append( headRow );
        for ( const v of vars ) {
            tBody.append( makeRow( v, v.name ) );
        }
        table.append( tHead, tBody );
        for ( const func of funcs ) {
            table.append( makeSection( func ) );
        }
        rootDiv.append( table );
        return;
    }

    function makeSection( func ) {
        // header row and local variables of a function; closed until the user clicks the header
        const section  = document.createElement( 'tbody' );
        const headRow  = makeElem( 'tr', 'sectionHead' );
        const headCell = makeElem( 'td', '' );
        const headText = makeElem( 'div', 'sectionText', '', 'Local variables of ' + func.name + '( ) at the end of its last call' );
        headCell.colSpan = columns.length;
        headText.append( makeElem( 'span', 'arrow' ),
                         makeElem( 'span', 'funcName', func.name + '( )' ),
                         makeElem( 'span', 'dim', func.calls === 1 ? '1 call' : 'last of ' + func.calls + ' calls' ) );
        headCell.append( headText );
        headRow.append( headCell );
        section.append( headRow );
        section.className = openSections.has( func.name ) ? 'section open' : 'section';
        for ( const v of func.vars ) {
            section.append( makeRow( v, func.name + '/' + v.name ) );
        }
        headRow.addEventListener( 'click', ( ) => {
            if ( section.classList.toggle( 'open' ) ) { openSections.add   ( func.name ); }
            else                                      { openSections.delete( func.name ); }
        } );
        return section;
    }

    function makeRow( v, key ) {
        const row       = document.createElement( 'tr' );
        const nameCell  = makeElem( 'td', 'name', '', v.name + '  (' + [ v.size, v[ 'class' ] ].filter( Boolean ).join( ' ' ) + ')' );
        const valueCell = makeElem( 'td', 'value', '' );
        const meta      = getMeta( v );
        nameCell.append( makeElem( 'div', 'nameText', v.name ) );
        if ( meta ) {
            valueCell.append( makeElem( 'span', 'meta', meta ) );
        }
        valueCell.append( makeElem( 'span', 'short', v.value ),
                          makeElem( 'div' , v.size.includes( '×' ) ? 'full matrix' : 'full', v.detail || v.value ) );
        row.append( nameCell, valueCell,
                    makeElem( 'td', 'size dim' , v.size       ),
                    makeElem( 'td', 'class dim', v[ 'class' ] ) );
        if ( expandedNames.has( key ) ) {
            row.classList.add( 'expanded' );
        }
        row.addEventListener( 'click', ( ) => {
            if ( window.getSelection( ).toString( ) ) {
                return;                                    // the user selects text to copy it
            }
            const isExpanded = row.classList.toggle( 'expanded' );
            if ( isExpanded ) { expandedNames.add   ( key ); }
            else              { expandedNames.delete( key ); }
        } );
        return row;
    }

    function getMeta( v ) {
        // compact layout: size and type in front of the value; nothing for plain numbers and strings
        const cls = v[ 'class' ];
        if ( cls.startsWith( 'ndarray ' ) ) {
            return v.size + ' ' + cls.slice( 8 );          // '6×4 float64'
        }
        if ( cls.includes( ' ' ) ) {
            return v.size + ' ' + cls;                     // other arrays, e.g. 'Series float64'
        }
        if ( scalarClasses.test( cls ) || v.value === '<' + cls + '>' ) {
            return '';
        }
        return [ v.size, cls ].filter( Boolean ).join( ' ' );    // '3 list', 'LinearModel'
    }

    function makeElem( tag, className, text, title ) {
        const elem = document.createElement( tag );
        if ( className ) { elem.className   = className; }
        if ( text      ) { elem.textContent = text;      }
        if ( title     ) { elem.title       = title;     }  // hover text
        return elem;
    }
</script>
</body>
</html>`;
}


module.exports = { activate, deactivate };
