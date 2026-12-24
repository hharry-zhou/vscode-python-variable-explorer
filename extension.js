// Variable Explorer for Python Scripts: runs a Python script in a persistent IPython terminal and shows its
// variables in a view, like the MATLAB workspace.
//
// Flow: the run button starts python/runner.py as the process of a terminal (output appears there).
// After every executed cell the runner writes a JSON summary of the user variables to a vars file;
// this extension watches the file and sends its content to the webview "Variables".
// Further runs type  %wsrun "<script>"  into the same terminal, so the variables persist.
// An edited value is also assigned by a command in the terminal, e.g.  matrix[0, 1] = 2.5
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
const varsDirName  = 'python-script-variable-explorer';    // folder of the vars files in the temporary directory

const sharedKey    = '';                                   // key of the shared session; dedicated sessions: path of the script
const sessions     = new Map( );                           // key -> { key, label, title, term, varsFilePath, data, isBusy, id, lastEdit }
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


function editValue( msg ) {
    // Message of the view: assign the expression msg.text to a variable (row, col: null) or to one of its cells.
    // The commands come from the runner; the view only names the variable and the cell.
    const session = varsProvider.session;
    const text    = String( msg.text ).trim( );
    if ( !isSessionAlive( session ) || session.id !== msg.session || !isCompleteExpr( text ) ) {
        return;
    }
    if ( session.isBusy ) {
        vscode.window.showWarningMessage( `${ session.label }: values can be edited when the script has finished.` );
        varsProvider.post( );
        return;
    }
    const variable = ( session.data.vars || [ ] ).find( ( v ) => v.name === msg.name );
    const matrix   = variable && variable.matrix;
    let   template = variable && variable.edit && variable.edit.command;
    if ( matrix && Number.isInteger( msg.row ) && Number.isInteger( msg.col ) ) {
        template = ( matrix.castCols || [ ] ).includes( msg.col ) ? matrix.castCommand : matrix.command;
    }
    if ( !template ) {
        return;
    }
    const value      = /^[+-]?(nan|inf)$/i.test( text ) ? `float("${ text }")` : text;     // not defined as names in Python
    session.lastEdit = template.replace( /\{(row|col|)\}/g, ( match, key ) => ( key === '' ) ? value : String( msg[ key ] ) );
    session.term.sendText( session.lastEdit );
    return;
}


function isCompleteExpr( text ) {
    // False for texts after which the prompt would wait for further lines: open brackets or strings,
    // ':' or '\\' at the end; a comment would hide the rest of the command. All other errors are
    // reported by Python. Also used in the view.
    const closing = { '(': ')', '[': ']', '{': '}' };
    const stack   = [ ];
    let   last    = '';
    for ( let i = 0; i < text.length; i++ ) {
        const char = text[ i ];
        if ( char < ' ' || char === '\x7f' || char === '#' ) {
            return false;                                  // control characters, e.g. a line break
        }
        if ( char === '"' || char === "'" ) {
            const quote = text.startsWith( char.repeat( 3 ), i ) ? char.repeat( 3 ) : char;
            i += quote.length;
            while ( i < text.length && !text.startsWith( quote, i ) ) {
                i += ( text[ i ] === '\\' ) ? 2 : 1;
            }
            if ( i >= text.length ) {
                return false;
            }
            i += quote.length - 1;
        } else if ( char in closing ) {
            stack.push( closing[ char ] );
        } else if ( ')]}'.includes( char ) && stack.pop( ) !== char ) {
            return false;
        }
        last = ( char === ' ' ) ? last : char;
    }
    return last !== '' && last !== ':' && last !== '\\' && stack.length === 0;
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
    const session = { key, label, title, term, varsFilePath, data: { vars: [ ] }, isBusy: true, id: lastFileId, lastEdit: null };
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
            console.warn( `[variable explorer] unreadable vars file: ${ parseErr }` );
            return;
        }
        if ( varsProvider.session === session ) {
            varsProvider.post( );
        }
        if ( session.lastEdit !== null && session.data.command === session.lastEdit ) {
            session.lastEdit = null;
            if ( session.data.error ) {                    // the terminal may be hidden behind the table
                vscode.window.showWarningMessage( `The value was not changed. ${ session.data.error }` );
            }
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
        console.warn( `[variable explorer] Python extension API not available: ${ err }` );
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
            } else if ( msg.type === 'edit' ) {
                editValue( msg );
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
            this.view.webview.postMessage( { type   : 'state',
                                             session: session ? session.id     : null,
                                             data   : session ? session.data   : null,
                                             busy   : session ? session.isBusy : false } );
        }
        return;
    }
}


function getWebviewHtml( nonce ) {
    // Two layouts, chosen by the width of the view (CSS media query):
    // wide   (e.g. bottom panel): table Name | Value | Size | Class;
    // narrow (side bar)         : Name | Value, size and type grey in front of the value (as in the
    //                             MATLAB workspace: '6×4 float64').
    // Both fit the width of the view: long values are cut with an ellipsis, and a click on a row
    // shows the full value (arrays and DataFrames as a table). A double click on a value edits it.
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
    /* all columns stay visible: the value takes the remaining width and is cut with an ellipsis */
    table       { width: 100%; border-collapse: separate; border-spacing: 0; }
    th, td      { padding: 1px 8px; line-height: 20px; white-space: nowrap; text-align: left; vertical-align: top;
                  border-right: 1px solid var(--grid); border-bottom: 1px solid var(--grid); }
    th:last-child, td:last-child { border-right: none; }
    th          { position: sticky; top: 0; z-index: 2; font-weight: normal;
                  color: var(--vscode-descriptionForeground); background-color: var(--background);
                  border-bottom-color: var(--gridHead); }
    td.value    { width: 100%; max-width: 0; overflow: hidden; text-overflow: ellipsis; font-family: var(--vscode-editor-font-family); }
    .nameText   { max-width: 30vw; overflow: hidden; text-overflow: ellipsis; }
    td.class    { max-width: 25vw; overflow: hidden; text-overflow: ellipsis; }
    .dim, .meta { color: var(--vscode-descriptionForeground); }
    .meta       { display: none; margin-right: 0.6em; font-family: var(--vscode-font-family); }
    .full       { display: none; white-space: pre-wrap; overflow-wrap: anywhere; }
    .matrix     { white-space: pre; overflow-wrap: normal; overflow-x: auto; }     /* keep matrix rows in one line */
    tr.expanded .short { display: none; }
    tr.expanded .full  { display: block; }
    tr.expanded > td.value { white-space: normal; }
    /* matrix: table with row and column numbers that stay visible when scrolling */
    .grid       { max-height: max(60vh, 160px); overflow: auto; cursor: auto; }
    .grid table { width: max-content; }
    .grid th, .grid td { padding: 0 8px; line-height: 18px; text-align: right; border: none; background-image: none; }
    .grid th    { z-index: 1; font-family: var(--vscode-font-family); }
    .grid tbody th { left: 0; }
    .grid thead th:first-child { left: 0; z-index: 2; }
    /* editing */
    input.edit  { box-sizing: border-box; height: 18px; padding: 0 3px; border: 1px solid var(--vscode-focusBorder); outline: none;
                  color: var(--vscode-input-foreground); background-color: var(--vscode-input-background);
                  font-family: var(--vscode-editor-font-family); font-size: inherit; }
    td.value > .short > input.edit { width: 100%; }
    input.invalid { border-color: var(--vscode-inputValidation-errorBorder, red); }
    .pending    { font-style: italic; opacity: 0.7; }
    .grid td.editable { cursor: cell; }
    tbody tr    { cursor: pointer; }
    tr:hover > td { background-image: linear-gradient(var(--vscode-list-hoverBackground), var(--vscode-list-hoverBackground)); }
    /* functions: header row, below it the indented variables */
    .section tr:not(.sectionHead)            { display: none; }
    .section.open tr:not(.sectionHead)       { display: table-row; }
    .section td.name                         { padding-left: 24px; }
    .sectionHead td                          { border-right: none; }
    .arrow::before                           { content: '▸'; display: inline-block; width: 16px; }
    .section.open .arrow::before             { content: '▾'; }
    .funcName                                { margin-right: 1em; }
    .note       { padding: 6px 8px; color: var(--vscode-descriptionForeground); }
    .busy       { font-style: italic; }

    @media (max-width: 479px) {                            /* narrow: compact layout */
        :root                { --background: var(--vscode-sideBar-background); }
        .size, .class        { display: none; }
        th.value, td.value   { border-right: none; }
        .nameText            { max-width: 40vw; overflow: hidden; text-overflow: ellipsis; }
        .meta                { display: inline; }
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

    const grids         = new Map( );                      // key of the row -> scrollable matrix table
    let   shown         = { session: null, busy: false };  // state shown at the moment
    let   nextState     = null;                            // state received while a value is being edited
    let   editor        = null;                            // input field of the value being edited

    window.addEventListener( 'message', ( event ) => {
        const state = event.data;
        if ( state.type !== 'state' ) {
            return;
        }
        if ( editor !== null && state.session === shown.session && !state.busy ) {
            nextState = state;                             // do not take the input field away
            return;
        }
        editor = null;
        render( state );
    } );
    vscode.postMessage( { type: 'ready' } );

    ${ isCompleteExpr.toString( ) }

    function startEdit( host, text, target ) {
        // Replace the text of the element by an input field with the exact value; Enter: assign, Esc or a click elsewhere: cancel
        if ( editor !== null || shown.busy ) {
            return;
        }
        const oldText = host.textContent;
        const input   = makeElem( 'input', 'edit' );
        const close   = ( newText ) => {
            if ( editor !== input ) {
                return;                                    // already closed (removing the field triggers 'blur')
            }
            editor           = null;
            host.textContent = newText;
            if ( nextState !== null ) {
                const state = nextState;
                nextState   = null;
                render( state );
            }
        };
        input.value = text;
        input.size  = Math.max( text.length + 1, 8 );
        input.addEventListener( 'click'   , ( event ) => event.stopPropagation( ) );
        input.addEventListener( 'dblclick', ( event ) => event.stopPropagation( ) );
        input.addEventListener( 'blur'    , ( ) => close( oldText ) );
        input.addEventListener( 'input'   , ( ) => { input.className = 'edit'; } );
        input.addEventListener( 'keydown' , ( event ) => {
            const newText = input.value.trim( );
            if ( event.key === 'Escape' || ( event.key === 'Enter' && ( newText === text || newText === '' ) ) ) {
                close( oldText );
            } else if ( event.key === 'Enter' && !isCompleteExpr( newText ) ) {
                input.className = 'edit invalid';
            } else if ( event.key === 'Enter' ) {
                host.classList.add( 'pending' );           // until the runner reports the new value
                vscode.postMessage( { type: 'edit', session: shown.session, text: newText, ...target } );
                close( newText );
            }
        } );
        editor = input;
        host.replaceChildren( input );
        input.focus( );
        input.select( );
        return;
    }

    function render( state ) {
        const scrollPos = [ ...grids ].map( ( [ key, grid ] ) => [ key, grid.scrollTop, grid.scrollLeft ] );
        shown           = state;
        nextState       = null;
        grids.clear( );
        renderTable( state );
        for ( const [ key, top, left ] of scrollPos ) {    // an update must not scroll the matrices back
            if ( grids.has( key ) ) {
                grids.get( key ).scrollTop  = top;
                grids.get( key ).scrollLeft = left;
            }
        }
        return;
    }

    function renderTable( state ) {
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
        const valueText = makeElem( 'span', 'short', v.value );
        valueCell.append( valueText );
        let hasDetail = false;
        const addDetail = ( ) => {                         // only when needed: a matrix can have many cells
            if ( !hasDetail ) {
                valueCell.append( v.matrix ? makeGrid( v, key )
                                           : makeElem( 'div', v.size.includes( '×' ) ? 'full matrix' : 'full', v.detail || v.value ) );
            }
            hasDetail = true;
        };
        row.append( nameCell, valueCell,
                    makeElem( 'td', 'size dim' , v.size       ),
                    makeElem( 'td', 'class dim', v[ 'class' ] ) );
        if ( expandedNames.has( key ) ) {
            row.classList.add( 'expanded' );
            addDetail( );
        }
        if ( v.edit ) {
            valueCell.title = 'Double-click to edit';
            valueCell.addEventListener( 'dblclick', ( ) => {
                row.classList.remove( 'expanded' );        // expanded by the first click
                expandedNames.delete( key );
                startEdit( valueText, v.edit.text, { name: v.name, row: null, col: null } );
            } );
        }
        row.addEventListener( 'click', ( event ) => {
            if ( event.detail > 1 || window.getSelection( ).toString( ) ) {
                return;                                    // double click, or the user selects text to copy it
            }
            const isExpanded = row.classList.toggle( 'expanded' );
            addDetail( );
            if ( isExpanded ) { expandedNames.add   ( key ); }
            else              { expandedNames.delete( key ); }
        } );
        return row;
    }

    function makeGrid( v, key ) {
        // table of an array or DataFrame with row and column labels; '…' where rows or columns are left out
        const matrix    = v.matrix;
        const rowLabels = matrix.rowLabels || matrix.rows.map( String );
        const colLabels = matrix.colLabels || matrix.cols.map( String );
        const isGap  = ( indices, i ) => i > 0 && indices[ i ] !== indices[ i - 1 ] + 1;
        const makeRowOf = ( head, texts, tag, finishCell ) => {
            const row = document.createElement( 'tr' );
            row.append( makeElem( 'th', '', head ) );
            texts.forEach( ( text, i ) => {
                if ( isGap( matrix.cols, i ) ) {
                    row.append( makeElem( tag, '', '…' ) );
                }
                const cell = makeElem( tag, '', text );
                finishCell( cell, i );
                row.append( cell );
            } );
            return row;
        };
        const grid  = makeElem( 'div', 'full grid' );
        const table = document.createElement( 'table' );
        const tHead = document.createElement( 'thead' );
        const tBody = document.createElement( 'tbody' );
        if ( matrix.corner || colLabels.some( Boolean ) ) {                     // vectors have no column labels
            tHead.append( makeRowOf( matrix.corner, colLabels, 'th', ( cell, j ) => { cell.title = ( matrix.colTitles || [ ] )[ j ] || ''; } ) );
        }
        matrix.cells.forEach( ( texts, i ) => {
            if ( isGap( matrix.rows, i ) ) {
                tBody.append( makeRowOf( '…', texts.map( ( ) => '…' ), 'td', ( ) => { } ) );
            }
            tBody.append( makeRowOf( rowLabels[ i ], texts, 'td', ( cell, j ) => {
                const editText = matrix.edits ? matrix.edits[ i ][ j ] : null;
                if ( editText !== null ) {
                    cell.className = 'editable';
                    cell.title     = 'Double-click to edit';
                    cell.addEventListener( 'dblclick', ( ) => startEdit( cell, editText, { name: v.name, row: matrix.rows[ i ], col: matrix.cols[ j ] } ) );
                }
            } ) );
        } );
        table.append( tHead, tBody );
        grid.append( table );
        grid.addEventListener( 'click'   , ( event ) => event.stopPropagation( ) );  // clicks into the matrix do not close it
        grid.addEventListener( 'dblclick', ( event ) => event.stopPropagation( ) );
        grids.set( key, grid );
        return grid;
    }

    function getMeta( v ) {
        // compact layout: size and type in front of the value; nothing for plain numbers and strings
        const cls = v[ 'class' ];
        if ( cls.startsWith( 'ndarray ' ) ) {
            return v.size + ' ' + cls.slice( 8 );          // '6×4 float64'
        }
        if ( cls.includes( ' ' ) ) {
            return v.size + ' ' + cls;                     // e.g. 'Series float64'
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
