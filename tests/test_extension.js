// Checks of extension.js without VS Code: the module 'vscode' is replaced by a small stand-in.
// Prints every result next to the expected value; exit code 1 if one differs.
//
// Run:  node tests/test_extension.js
'use strict';

const assert       = require( 'assert' );
const childProcess = require( 'child_process' );
const fs           = require( 'fs' );
const Module       = require( 'module' );
const os           = require( 'os' );
const path         = require( 'path' );
const vm           = require( 'vm' );

// ---- temporary directory of its own, so that no files of real sessions are touched
const tmpDir  = fs.mkdtempSync( path.join( os.tmpdir( ), 'panel-test-' ) );
process.env.TEMP = process.env.TMP = process.env.TMPDIR = tmpDir;
const varsDir = path.join( tmpDir, 'vscode-workspace-panel' );
fs.mkdirSync( varsDir );

// ---- conda-like interpreter
const isWindows  = process.platform === 'win32';
const prefix     = path.join( tmpDir, 'envs', 'demo' );
const pythonPath = isWindows ? path.join( prefix, 'python.exe' ) : path.join( prefix, 'bin', 'python' );
fs.mkdirSync( path.join( prefix, 'conda-meta' ), { recursive: true } );

// ---- stand-in for VS Code
class Uri { constructor( fsPath ) { this.fsPath = fsPath; this.scheme = 'file'; } }
const terminals     = [ ];
const errorMessages = [ ];
const commands      = { };
let   provider      = null;
let   closeTerminal = null;

function createTerminal( options ) {
    const term = { options, sent: [ ], exitStatus: undefined, sendText( text ) { this.sent.push( text ); }, show( ) { }, dispose( ) { } };
    terminals.push( term );
    return term;
}

const pythonApi = { environments: {
    getActiveEnvironmentPath: ( ) => ( { path: pythonPath } ),
    resolveEnvironment      : async ( ) => { await wait( 100 ); return { executable: { uri: { fsPath: pythonPath } } }; },
} };
const vscode = {
    Uri,
    ThemeIcon : class { },
    commands  : { registerCommand: ( name, func ) => { commands[ name ] = func; } },
    extensions: { getExtension: ( ) => ( { isActive: true, exports: pythonApi } ) },
    window    : {
        createTerminal,
        registerWebviewViewProvider: ( id, viewProvider ) => { provider = viewProvider; },
        onDidCloseTerminal         : ( func ) => { closeTerminal = func; },
        showErrorMessage           : async ( text ) => { errorMessages.push( text ); },
        showWarningMessage         : async ( ) => { },
    },
    workspace : {
        openTextDocument  : async ( uri ) => ( { uri, isDirty: false, isUntitled: false } ),
        getWorkspaceFolder: ( ) => ( { uri: { fsPath: tmpDir } } ),
        getConfiguration  : ( ) => ( { get: ( ) => '' } ),
    },
};
const origLoad = Module._load;
Module._load = function ( request, ...rest ) { return request === 'vscode' ? vscode : origLoad.call( this, request, ...rest ); };

let nFailed = 0;
function check( text, result, expected ) {
    let isEqual = true;
    try { assert.deepStrictEqual( result, expected ); } catch ( err ) { isEqual = false; }
    nFailed += isEqual ? 0 : 1;
    console.log( `${ isEqual ? 'ok    ' : 'FAILED' } ${ text }: ${ JSON.stringify( result ) }   expected: ${ JSON.stringify( expected ) }` );
}
// ---- minimal page for the script of the view
class Elem {
    constructor( tag ) { this.tag = tag; this.children = [ ]; this.textContent = ''; this.className = ''; this.listeners = { }; }
    get classList( ) {
        const names = ( ) => this.className.split( ' ' ).filter( Boolean );
        return { add     : ( name ) => { this.className = [ ...names( ), name ].join( ' ' ); },
                 contains: ( name ) => names( ).includes( name ),
                 toggle  : ( name ) => { const isOn = !names( ).includes( name );
                                         this.className = ( isOn ? [ ...names( ), name ] : names( ).filter( ( n ) => n !== name ) ).join( ' ' );
                                         return isOn; } };
    }
    append( ...elems )          { this.children.push( ...elems ); }
    replaceChildren( ...elems ) { this.children = elems; }
    addEventListener( type, func ) { this.listeners[ type ] = func; }
    text( )                     { return this.textContent + this.children.map( ( c ) => c.text( ) ).join( ' ' ); }
    find( cls )                 { return [ ...( this.classList.contains( cls ) ? [ this ] : [ ] ), ...this.children.flatMap( ( c ) => c.find( cls ) ) ]; }
}
function openPage( script ) {
    const root   = new Elem( 'div' );
    const window = { listeners: { }, addEventListener( type, func ) { this.listeners[ type ] = func; }, getSelection: ( ) => '' };
    vm.runInNewContext( script, { window, document: { getElementById: ( ) => root, createElement: ( tag ) => new Elem( tag ) },
                                  acquireVsCodeApi: ( ) => ( { postMessage( ) { } } ) } );
    return { root, show: ( data ) => window.listeners.message( { data: { type: 'state', busy: false, data } } ) };
}
function wait( ms ) { return new Promise( ( resolve ) => setTimeout( resolve, ms ) ); }


async function main( ) {
    const deadPid = childProcess.spawnSync( process.execPath, [ '-e', '' ] ).pid;
    fs.writeFileSync( path.join( varsDir, `vars-${ deadPid }-1.crash.txt` )     , '' );
    fs.writeFileSync( path.join( varsDir, `vars-${ process.ppid }-1.json` )     , '' );

    const extension = require( '../extension.js' );
    extension.activate( { subscriptions: [ ], asAbsolutePath: ( relPath ) => path.join( __dirname, '..', relPath ) } );
    await wait( 200 );
    check( 'old files: only the one of the running process stays', fs.readdirSync( varsDir ), [ `vars-${ process.ppid }-1.json` ] );

    const uri = new Uri( path.join( tmpDir, 'demo.py' ) );
    await Promise.all( [ commands[ 'workspacePanel.run' ]( uri ), commands[ 'workspacePanel.run' ]( uri ) ] );
    check( 'double click on the run button: number of terminals', terminals.length, 1 );
    const term = terminals[ 0 ];
    check( 'conda interpreter: CONDA_PREFIX of the terminal'    , term.options.env.CONDA_PREFIX, prefix );
    check( 'conda interpreter: first entry of PATH'             , term.options.env.PATH.split( path.delimiter )[ 0 ], isWindows ? prefix : path.join( prefix, 'bin' ) );

    await wait( 600 );
    commands[ 'workspacePanel.run' ]( uri );
    commands[ 'workspacePanel.run' ]( uri );
    await wait( 100 );
    check( 'run again: number of terminals'                     , terminals.length, 1 );
    check( 'run again: commands typed into the terminal'        , term.sent, [ `%wsrun "${ uri.fsPath.replace( /\\/g, '/' ) }"` ] );

    const varsFilePath = term.options.shellArgs[ 1 ];
    fs.writeFileSync( varsFilePath, '{"vars": [{"name": "a"}]}' );
    fs.writeFileSync( varsFilePath.replace( /\.json$/, '.crash.txt' ), 'stack' );
    await wait( 1000 );
    check( 'vars file reaches the view'                         , provider.data, { vars: [ { name: 'a' } ] } );

    const view = { webview: { onDidReceiveMessage( ) { }, postMessage( ) { } }, onDidDispose( ) { } };
    provider.resolveWebviewView( view );
    const script = /<script nonce="\w+">([\s\S]*?)<\/script>/.exec( view.webview.html )[ 1 ];
    check( 'script of the view has valid syntax'                , new vm.Script( script ) instanceof vm.Script, true );

    const page = openPage( script );
    const x    = { name: 'x', value: '1', size: '1', class: 'int', detail: '1' };
    const data = { vars: [ x ], functions: [ { name: 'calc', calls: 1000, vars: [ x ] }, { name: 'once', calls: 1, vars: [ x ] } ] };
    const isOpen = ( ) => page.root.find( 'section' ).map( ( s ) => s.classList.contains( 'open' ) );
    page.show( data );
    check( 'functions: headers'                 , page.root.find( 'sectionHead' ).map( ( h ) => h.text( ).trim( ) ), [ 'calc( ) last of 1000 calls', 'once( ) 1 call' ] );
    check( 'functions: closed at first'         , isOpen( ), [ false, false ] );
    page.root.find( 'sectionHead' )[ 0 ].listeners.click( );
    page.root.children[ 0 ].children[ 1 ].children[ 0 ].listeners.click( );
    page.show( data );
    check( 'functions: open one after an update', isOpen( ), [ true, false ] );
    check( 'expanded: only x of the main table' , page.root.find( 'expanded' ).length, 1 );
    page.show( { vars: [ ], functions: data.functions } );
    check( 'functions without other variables'  , page.root.find( 'section' ).length, 2 );
    page.show( { vars: [ ] } );
    check( 'no variables'                       , page.root.text( ).trim( ), 'No variables.' );

    term.exitStatus = { code: 0xC06D007F };
    closeTerminal( term );
    await wait( 200 );
    check( 'crash: error message', errorMessages, [ 'Python Workspace: the Python process ended with exit code 0xC06D007F.' ] );
    check( 'crash: files of the session are deleted', fs.readdirSync( varsDir ), [ `vars-${ process.ppid }-1.json` ] );
    check( 'crash: view shows no session', provider.data, null );

    fs.rmSync( tmpDir, { recursive: true, force: true } );
    console.log( nFailed === 0 ? '\nall checks passed' : `\n${ nFailed } check(s) FAILED` );
    process.exit( nFailed === 0 ? 0 : 1 );
}

main( ).catch( ( err ) => { console.error( err ); process.exit( 1 ); } );
