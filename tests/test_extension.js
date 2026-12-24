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
const varsDir = path.join( tmpDir, 'python-script-variable-explorer' );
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
const warnings      = [ ];
const commands      = { };
let   provider      = null;
let   closeTerminal = null;
let   selectTerminal = null;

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
        onDidChangeActiveTerminal  : ( func ) => { selectTerminal = func; },
        showErrorMessage           : async ( text ) => { errorMessages.push( text ); },
        showWarningMessage         : async ( text ) => { warnings.push( text ); },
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
    constructor( tag ) { this.tag = tag; this.children = [ ]; this.ownText = ''; this.className = ''; this.listeners = { }; this.scrollTop = 0; this.scrollLeft = 0; }
    get textContent( )          { return this.ownText; }
    set textContent( text )     { this.ownText = text; this.children = [ ]; }
    focus( ) { }
    select( ) { }
    get classList( ) {
        const names = ( ) => this.className.split( ' ' ).filter( Boolean );
        return { add     : ( name ) => { this.className = [ ...names( ), name ].join( ' ' ); },
                 remove  : ( name ) => { this.className = names( ).filter( ( n ) => n !== name ).join( ' ' ); },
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
    const sent   = [ ];
    const window = { listeners: { }, addEventListener( type, func ) { this.listeners[ type ] = func; }, getSelection: ( ) => '' };
    vm.runInNewContext( script, { window, document: { getElementById: ( ) => root, createElement: ( tag ) => new Elem( tag ) },
                                  acquireVsCodeApi: ( ) => ( { postMessage( msg ) { sent.push( { ...msg } ); } } ) } );
    return { root, sent, show: ( data, session = 1, busy = false ) => window.listeners.message( { data: { type: 'state', session, busy, data } } ) };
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
    check( 'vars file reaches the view'                         , provider.session.data, { vars: [ { name: 'a' } ] } );

    const view = { webview: { onDidReceiveMessage( ) { }, postMessage( msg ) { this.state = msg; } }, onDidDispose( ) { } };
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
    page.root.children[ 0 ].children[ 1 ].children[ 0 ].listeners.click( { detail: 1 } );
    page.show( data );
    check( 'functions: open one after an update', isOpen( ), [ true, false ] );
    check( 'expanded: only x of the main table' , page.root.find( 'expanded' ).length, 1 );
    page.show( { vars: [ ], functions: data.functions } );
    check( 'functions without other variables'  , page.root.find( 'section' ).length, 2 );
    const matrix = { rows: [ 0, 1, 8, 9 ], cols: [ 0, 5 ], cells: [ [ 'a', 'b' ], [ 'c', 'd' ], [ 'e', 'f' ], [ 'g', 'h' ] ] };
    page.show( { vars: [ { name: 'm', value: '[[…]]', size: '10×6', class: 'ndarray float64', detail: '', matrix } ] } );
    const matrixRow = page.root.children[ 0 ].children[ 1 ].children[ 0 ];
    check( 'matrix: table is built on click'    , page.root.find( 'grid' ).length, 0 );
    matrixRow.listeners.click( { detail: 1 } );
    matrixRow.listeners.click( { detail: 1 } );
    matrixRow.listeners.click( { detail: 1 } );
    const gridRows = page.root.find( 'grid' ).map( ( g ) => g.children[ 0 ].children.flatMap( ( part ) => part.children.map( ( r ) => r.children.map( ( c ) => c.textContent ).join( ' ' ) ) ) );
    check( 'matrix: rows, columns and gaps'     , gridRows, [ [ ' 0 … 5', '0 a … b', '1 c … d', '… … … …', '8 e … f', '9 g … h' ] ] );

    // ---- editing in the view
    const calls    = { stopPropagation( ) { } };
    const key      = ( input, name, text ) => { input.value = text; input.listeners.keydown( { key: name } ); };
    const findEdit = ( ) => page.root.find( 'edit' )[ 0 ];
    const editVars = [ { name: 'n', value: '0.333333', size: '1', class: 'float', detail: '', edit: { text: '0.3333333333333333', command: 'n = {}' } },
                       { name: 'f', value: 'columns: a, b', size: '2×2', class: 'DataFrame', detail: '',
                         matrix: { rows: [ 0, 9 ], cols: [ 0, 1 ], cells: [ [ '1.50', 'x' ], [ '2.50', 'y' ] ], edits: [ [ '1.5', "'x'" ], [ '2.5', null ] ],
                                   rowLabels: [ 'r0', 'r9' ], colLabels: [ 'a', 'b' ], colTitles: [ 'float64', 'object' ], corner: 'id',
                                   castCols: [ 1 ], command: 'f.iat[{row}, {col}] = {}', castCommand: 'f.iat[{row}, {col}] = type(f.iat[{row}, {col}])({})' } },
                       { name: 'o', value: '<Model>', size: '', class: 'Model', detail: '' } ];
    page.show( { vars: editVars } );
    page.sent.length = 0;
    const [ numberRow, frameRow, objectRow ] = page.root.children[ 0 ].children[ 1 ].children;
    check( 'edit: only editable values react'   , [ numberRow, objectRow ].map( ( r ) => 'dblclick' in r.children[ 1 ].listeners ), [ true, false ] );
    numberRow.listeners.click( { detail: 1 } );
    numberRow.listeners.click( { detail: 2 } );
    numberRow.children[ 1 ].listeners.dblclick( calls );
    check( 'edit: field with the exact value'   , [ findEdit( ).value, page.root.find( 'expanded' ).length ], [ '0.3333333333333333', 0 ] );
    key( findEdit( ), 'Escape', '5' );
    check( 'edit: Esc restores the value'       , [ page.root.find( 'edit' ).length, page.root.find( 'short' )[ 0 ].text( ), page.sent.length ], [ 0, '0.333333', 0 ] );
    numberRow.children[ 1 ].listeners.dblclick( calls );
    key( findEdit( ), 'Enter', '( 5' );
    check( 'edit: incomplete input is marked'   , [ findEdit( ).className, page.sent.length ], [ 'edit invalid', 0 ] );
    key( findEdit( ), 'Enter', ' 5 ' );
    check( 'edit: Enter sends the text'         , page.sent, [ { type: 'edit', session: 1, text: '5', name: 'n', row: null, col: null } ] );
    frameRow.listeners.click( { detail: 1 } );
    const grid  = page.root.find( 'grid' )[ 0 ];
    const lines = grid.children[ 0 ].children.flatMap( ( part ) => part.children );
    check( 'DataFrame: labels and gap'          , lines.map( ( r ) => r.children.map( ( c ) => c.textContent ).join( ' ' ) ), [ 'id a b', 'r0 1.50 x', '… … …', 'r9 2.50 y' ] );
    check( 'DataFrame: editable cells'          , page.root.find( 'editable' ).length, 3 );
    grid.scrollTop = 40;
    lines[ 3 ].children[ 1 ].listeners.dblclick( calls );
    page.show( { vars: editVars.slice( 0, 2 ) } );
    check( 'edit: an update waits'              , [ findEdit( ).value, page.root.children[ 0 ].children[ 1 ].children.length ], [ '2.5', 3 ] );
    key( findEdit( ), 'Enter', 'nan' );
    check( 'edit: cell with row and column'     , page.sent[ 1 ], { type: 'edit', session: 1, text: 'nan', name: 'f', row: 9, col: 0 } );
    check( 'edit: then the update is shown'     , [ page.root.children[ 0 ].children[ 1 ].children.length, page.root.find( 'grid' )[ 0 ].scrollTop ], [ 2, 40 ] );
    page.root.find( 'editable' )[ 0 ].listeners.dblclick( calls );
    page.show( { vars: editVars }, 2 );
    check( 'edit: other session closes the field', page.root.find( 'edit' ).length, 0 );
    page.show( { vars: editVars }, 2, true );
    page.root.find( 'editable' )[ 0 ].listeners.dblclick( calls );
    check( 'edit: not while the script runs'    , page.root.find( 'edit' ).length, 0 );

    // ---- commands typed into the terminal
    let   postToExt = null;
    const editView  = { webview: { onDidReceiveMessage( func ) { postToExt = func; }, postMessage( msg ) { this.state = msg; } }, onDidDispose( ) { } };
    provider.resolveWebviewView( editView );
    fs.writeFileSync( varsFilePath, JSON.stringify( { vars: editVars } ) );
    await wait( 1000 );
    const sessionId = editView.webview.state.session;
    const nBefore   = term.sent.length;
    const edit      = ( name, text, row = null, col = null, session = sessionId ) => postToExt( { type: 'edit', session, name, text, row, col } );
    edit( 'n', '$& {row}' );
    edit( 'f', '-inf', 9, 0 );
    edit( 'f', '0.7', 0, 1 );
    edit( 'n', '1', null, null, -1 );
    edit( 'o', '1' );
    edit( 'unknown', '1' );
    for ( const text of [ '', '(', ')', "'a", "'''a'", '"a\\"', '5:', '5 \\', '1\n2', '1 # a', '( ]' ] ) {
        edit( 'n', text );
    }
    edit( 'n', `f( [ 1, { 'a': ")" } ], '''it's''' )` );
    check( 'edit: commands'                     , term.sent.slice( nBefore ), [ 'n = $& {row}', 'f.iat[9, 0] = float("-inf")', 'f.iat[0, 1] = type(f.iat[0, 1])(0.7)', `n = f( [ 1, { 'a': ")" } ], '''it's''' )` ] );
    edit( 'n', 'abc' );
    fs.writeFileSync( varsFilePath, JSON.stringify( { vars: editVars, command: 'n = abc', error: "NameError: name 'abc' is not defined" } ) );
    await wait( 1000 );
    check( 'edit: error is reported'            , warnings, [ "The value was not changed. NameError: name 'abc' is not defined" ] );
    fs.writeFileSync( varsFilePath, '{"vars": [{"name": "a"}]}' );
    await wait( 1000 );
    provider.resolveWebviewView( view );

    page.show( { vars: [ ] } );
    check( 'no variables'                       , page.root.text( ).trim( ), 'No variables.' );

    const runDedicated = commands[ 'workspacePanel.runDedicated' ];
    const otherUri     = new Uri( path.join( tmpDir, 'other.py' ) );
    await Promise.all( [ runDedicated( uri ), runDedicated( uri ), runDedicated( otherUri ) ] );
    check( 'dedicated: one new terminal per script', terminals.map( ( t ) => t.options.name ), [ 'Python Workspace', 'demo.py (Workspace)', 'other.py (Workspace)' ] );
    const [ , demoTerm, otherTerm ] = terminals;
    const varsPaths = terminals.map( ( t ) => t.options.shellArgs[ 1 ] );
    check( 'dedicated: every session has its own vars file', new Set( varsPaths ).size, 3 );
    await wait( 600 );
    await runDedicated( uri );
    check( 'dedicated, run again: same terminal', [ terminals.length, ...[ demoTerm, term ].map( ( t ) => t.sent.filter( ( text ) => text.startsWith( '%wsrun' ) ).length ) ], [ 3, 1, 1 ] );
    check( 'table shows the last run'           , [ view.title, view.webview.state.busy ], [ 'Variables – demo.py', true ] );
    fs.writeFileSync( varsPaths[ 1 ], '{"vars": [{"name": "d"}]}' );
    fs.writeFileSync( varsPaths[ 2 ], '{"vars": [{"name": "o"}]}' );
    await wait( 1000 );
    check( 'other sessions do not change the table', [ view.webview.state.data.vars[ 0 ].name, view.webview.state.busy ], [ 'd', false ] );
    selectTerminal( otherTerm );
    check( 'selected terminal: its variables'   , [ view.title, view.webview.state.data.vars[ 0 ].name ], [ 'Variables – other.py', 'o' ] );
    selectTerminal( { } );
    selectTerminal( undefined );
    check( 'terminal without session: no change', view.title, 'Variables – other.py' );
    commands[ 'workspacePanel.clear' ]( );
    check( 'clear: only the session in the table', terminals.map( ( t ) => t.sent.includes( '%reset -f' ) ), [ false, false, true ] );
    demoTerm.exitStatus = { code: 0 };
    closeTerminal( demoTerm );
    await wait( 200 );
    check( 'other terminal closed: table stays, only its files deleted', [ view.title, fs.existsSync( varsPaths[ 0 ] ), fs.existsSync( varsPaths[ 1 ] ), fs.existsSync( varsPaths[ 2 ] ) ],
                                                                         [ 'Variables – other.py', true, false, true ] );
    otherTerm.exitStatus = { code: undefined };
    closeTerminal( otherTerm );
    await wait( 200 );
    check( 'shown terminal closed: table shows the remaining session', [ view.title, view.webview.state.data.vars[ 0 ].name ], [ 'Variables', 'a' ] );

    term.exitStatus = { code: 0xC06D007F };
    closeTerminal( term );
    await wait( 200 );
    check( 'crash: error message', errorMessages, [ 'Python Workspace: the Python process ended with exit code 0xC06D007F.' ] );
    check( 'crash: files of the session are deleted', fs.readdirSync( varsDir ), [ `vars-${ process.ppid }-1.json` ] );
    check( 'crash: view shows no session', [ provider.session, view.title, view.webview.state.data ], [ null, 'Variables', null ] );

    fs.rmSync( tmpDir, { recursive: true, force: true } );
    console.log( nFailed === 0 ? '\nall checks passed' : `\n${ nFailed } check(s) FAILED` );
    process.exit( nFailed === 0 ? 0 : 1 );
}

main( ).catch( ( err ) => { console.error( err ); process.exit( 1 ); } );
