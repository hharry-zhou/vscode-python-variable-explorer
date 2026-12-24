"""Workspace runner of the VS Code extension "Python Workspace Panel".

The extension starts this file as the process of a terminal:

    python runner.py <varsFilePath> <rootDir> <scriptPath>

It runs the script in a persistent IPython shell: all output appears in the terminal, and the
shell stays open afterwards with all variables, like the MATLAB command window. After every
executed cell (script run or typed command) it writes a summary of all user variables to
<varsFilePath> (JSON); the extension watches this file and shows the variables in its view.

Re-runs: the extension types  %wsrun "<scriptPath>"  into the terminal. %wsrun
1. removes the modules below <rootDir> and the script folder from sys.modules, so that edited
   modules are imported fresh (like the User Module Reloader of Spyder),
2. puts the script folder first on sys.path (like plain python),
3. calls IPython's %run (fresh namespace for the script, results merged into the shell).

Scripts with a function main( ): its local variables would be lost when it returns. Therefore the
runner compiles the script with a hook at the end of main( ) and copies the local variables into
the shell, so that they appear in the view and can be used at the prompt.
"""
import ast
import faulthandler
import inspect
import json
import os
import reprlib
import sys
import time
import types
import warnings
from   pathlib           import Path
from   typing            import Any


class WorkspaceSession:
    """Hooks into an IPython shell: the %wsrun magic and a summary of the user variables after every cell."""
    # Constants
    maxValueChars   = 150                               # length of the value shown in the table
    maxDetailChars  = 4000                              # length of the full value (shown on click)
    writeRetries    = 5                                 # attempts to replace the vars file (Windows file locks)
    captureHookName = "__wsCaptureMainVars__"           # global name of the hook called at the end of main( )

    # Member variables
    shell           : Any                               # IPython TerminalInteractiveShell
    varsFilePath    : Path
    rootDir         : str                               # normalised; modules below it are re-imported on every run
    addedSysPath    : str          | None               # script folder put on sys.path by the last run
    shortRepr       : reprlib.Repr | None               # formatter of the table value
    longRepr        : reprlib.Repr | None               # formatter of the full value
    newMainVars     : dict[ str, Any ]                  # local variables of main( ), not yet copied into the shell
    mainVarIds      : dict[ str, int ]                  # name -> id of the variables copied from main( ); ids only, to keep no object alive


    # Methods
    def __init__( self                  ,
                  shell_        : Any   ,
                  varsFilePath_ : str   ,
                  rootDir_      : str   ) -> None :
        # Init variables
        self.shell        = shell_
        self.varsFilePath = Path( varsFilePath_ )
        self.rootDir      = os.path.normcase( os.path.abspath( rootDir_ ) )
        self.addedSysPath = None
        self.shortRepr    = None
        self.longRepr     = None
        self.newMainVars  = { }
        self.mainVarIds   = { }

        self.createReprs( )
        self.addHooks   ( )
        return


    def createReprs( self ) -> None :
        """Create the formatters of the short table value and the full value."""
        self.shortRepr           = reprlib.Repr( )
        self.shortRepr.maxlevel  = 2
        self.shortRepr.maxtuple  = 8
        self.shortRepr.maxlist   = 8
        self.shortRepr.maxset    = 8
        self.shortRepr.maxdict   = 5
        self.shortRepr.maxstring = 60
        self.shortRepr.maxother  = 60

        self.longRepr            = reprlib.Repr( )
        self.longRepr.maxlevel   = 4
        self.longRepr.maxtuple   = 50
        self.longRepr.maxlist    = 50
        self.longRepr.maxset     = 50
        self.longRepr.maxdict    = 30
        self.longRepr.maxstring  = self.maxDetailChars
        self.longRepr.maxother   = self.maxDetailChars
        return


    def addHooks( self ) -> None :
        """Register the %wsrun magic and the variable summary after every cell."""
        self.shell.register_magic_function( self.runScriptMagic ,
                                            magic_kind = "line"  ,
                                            magic_name = "wsrun" )
        self.shell.events.register( "post_run_cell", self.onPostRunCell )
        return


    def runScriptMagic( self        ,
                        line_ : str ) -> None :
        """%wsrun "<scriptPath>": run a script like plain python, with freshly imported user modules."""
        scriptPath = line_.strip( ).strip( '"' ).strip( "'" )
        scriptDir  = os.path.dirname( os.path.abspath( scriptPath ) )

        self.removeMainVars   ( )
        self.removeUserModules( scriptDir )
        self.setScriptSysPath ( scriptDir )
        self.shell.find_line_magic( "run" )( '"' + scriptPath + '"', runner = self.execScript )
        return


    def execScript( self                        ,
                    fileName_   : str           ,
                    globals_    : dict          ,
                    locals_     : dict          ,
                    exit_ignore : bool  = False ) -> None :
        """Execution function for %run: like IPython's safe_execfile, but with the hook at the end of main( )."""
        __tracebackhide__ = "__ipython_bottom__"                                # IPython: hide this frame in tracebacks
        code              = None
        try:
            code = self.compileScript( fileName_ )
        except Exception:                                                       # e.g. syntax error: reported by IPython below
            pass
        if code is None:
            self.shell.safe_execfile( fileName_, globals_, locals_, exit_ignore = exit_ignore )
            return
        globals_[ self.captureHookName ] = self.captureMainVars
        try:
            exec( code, globals_, locals_ )
        except SystemExit as status:
            if status.code and not exit_ignore:
                self.shell.showtraceback( exception_only = True )
        except BaseException:                                                   # also KeyboardInterrupt (Ctrl+C)
            self.shell.showtraceback( tb_offset = 1 )
        return


    def compileScript( self            ,
                       fileName_ : str ) -> types.CodeType :
        """Compile a script; the body of a top-level main( ) becomes  try: <body> finally: <hook>( ). Line numbers stay unchanged."""
        filePath = Path( fileName_ ).resolve( )
        tree     = ast.parse( filePath.read_bytes( ), filename = str( filePath ) )
        for node in tree.body:
            if isinstance( node, ast.FunctionDef ) and node.name == "main":
                nDoc      = 0 if ast.get_docstring( node, clean = False ) is None else 1     # the docstring stays the first statement
                hookCall  = ast.Expr( ast.Call( func     = ast.Name( self.captureHookName, ast.Load( ) ) ,
                                                args     = [ ]                                           ,
                                                keywords = [ ]                                           ) )
                if len( node.body ) > nDoc:
                    lastStmt  = node.body[ -1 ]
                    tryStmt   = ast.Try( body      = node.body[ nDoc : ] ,
                                         handlers  = [ ]                 ,
                                         orelse    = [ ]                 ,
                                         finalbody = [ hookCall ]        )
                    ast.copy_location( tryStmt , node.body[ nDoc ] )
                    ast.copy_location( hookCall, lastStmt          )
                    ast.fix_missing_locations( tryStmt )
                    node.body = node.body[ : nDoc ] + [ tryStmt ]
        return compile( tree, str( filePath ), "exec", dont_inherit = True )


    def captureMainVars( self ) -> None :
        """Hook at the end of main( ): keep its local variables if it was called from the top level of the script or at the prompt."""
        mainFrame   = sys._getframe( 1 )
        callerFrame = mainFrame.f_back
        callerName  = "" if callerFrame is None else callerFrame.f_code.co_name
        if callerName == "<module>" or callerName.startswith( "<cell line" ):
            self.newMainVars = { name : value for name, value in mainFrame.f_locals.items( ) if not name.startswith( "_" ) }
        return


    def addMainVars( self ) -> None :
        """Copy the captured local variables of main( ) into the shell; they replace variables of the same name."""
        self.shell.user_ns.update( self.newMainVars )
        self.mainVarIds.update( { name : id( value ) for name, value in self.newMainVars.items( ) } )
        self.newMainVars = { }
        return


    def removeMainVars( self ) -> None :
        """Before a run: remove the variables copied from the last main( ), unless they were reassigned since.

        Plain python would have released these objects at the end of main( ), too (e.g. an Exudyn
        SystemContainer attached to the renderer); the next run must not find them alive.
        """
        userNs = self.shell.user_ns
        for name, valueId in self.mainVarIds.items( ):
            if name in userNs and id( userNs[ name ] ) == valueId:
                del userNs[ name ]
        self.mainVarIds = { }
        return


    def removeUserModules( self             ,
                           scriptDir_ : str ) -> None :
        """Remove the modules below the root and the script folder from sys.modules, so that the next import reads the edited files."""
        userDirs = { self.rootDir, os.path.normcase( scriptDir_ ) }
        for modName, mod in list( sys.modules.items( ) ):
            try:
                modFile = getattr( mod, "__file__", None )
                if not modFile or modName == "__main__":
                    continue
                modPath = os.path.normcase( os.path.abspath( modFile ) )
                if "site-packages" in modPath:                                  # also a virtual environment inside the root
                    continue
                if any( modPath.startswith( userDir + os.sep ) for userDir in userDirs ):
                    del sys.modules[ modName ]
            except Exception:                                                   # odd module objects (lazy loaders)
                continue
        return


    def setScriptSysPath( self             ,
                          scriptDir_ : str ) -> None :
        """Put the script folder first on sys.path, as plain python does; remove the folder of the previous run."""
        if self.addedSysPath is not None and self.addedSysPath in sys.path:
            sys.path.remove( self.addedSysPath )
        if scriptDir_ in sys.path:
            self.addedSysPath = None
        else:
            sys.path.insert( 0, scriptDir_ )
            self.addedSysPath = scriptDir_
        return


    def onPostRunCell( self          ,
                       result_ : Any ) -> None :
        """IPython event after every cell: write the variable summary; an error here must never break the shell."""
        try:
            self.addMainVars  ( )
            self.writeVarsFile( )
        except Exception as err:
            print( f"[workspace panel] could not write the variables: {err}", file = sys.stderr )
        return


    def writeVarsFile( self ) -> None :
        """Write the summary of all user variables to the vars file (written to a temporary file, then replaced)."""
        data    = { "time" : time.time( )            ,
                    "vars" : self.getVarSummaries( ) }
        tmpPath = self.varsFilePath.with_suffix( ".tmp" )
        tmpPath.write_text( json.dumps( data, ensure_ascii = False ), encoding = "utf-8" )
        for attempt in range( self.writeRetries ):
            try:
                os.replace( tmpPath, self.varsFilePath )
                break
            except PermissionError:                                             # the extension reads the file right now
                if attempt == self.writeRetries - 1:
                    raise
                time.sleep( 0.05 )
        return


    def getVarSummaries( self ) -> list[ dict[ str, str ] ] :
        """Name, value, size and class of every user variable, sorted by name."""
        userNs    = self.shell.user_ns
        hiddenNs  = self.shell.user_ns_hidden                                   # In, Out, exit, get_ipython, ...
        summaries = [ ]
        for name in sorted( userNs, key = str.lower ):
            value = userNs[ name ]
            if name.startswith( "_" ):
                continue
            if name in hiddenNs and hiddenNs[ name ] is value:
                continue
            if not self.isDataValue( value ):
                continue
            summaries.append( self.getVarSummary( name, value ) )
        return summaries


    @staticmethod
    def isDataValue( value_ : Any ) -> bool :
        """True for data (shown); False for modules, functions, classes and typing constructs (hidden, like in MATLAB)."""
        if inspect.ismodule( value_ ) or inspect.isroutine( value_ ) or inspect.isclass( value_ ):
            return False
        if isinstance( value_, ( types.GenericAlias, types.UnionType ) ):
            return False
        valueModule = type( value_ ).__module__
        if valueModule in ( "typing", "typing_extensions" ):
            return False
        if valueModule == "numpy" and type( value_ ).__name__ == "ufunc":     # np.sin, np.sqrt, ...
            return False
        return True


    def getVarSummary( self          ,
                       name_  : str  ,
                       value_ : Any  ) -> dict[ str, str ] :
        """Table row of one variable: name, short value, size, class and full value (shown on click)."""
        try:
            valueStr, detailStr = self.getValueStrings( value_ )
        except Exception as err:                                                # broken __repr__ of a user object
            valueStr  = f"<repr failed: {type( err ).__name__}>"
            detailStr = valueStr
        return { "name"   : name_                                                       ,
                 "value"  : self.shorten( " ".join( valueStr.split( ) ), self.maxValueChars ) ,
                 "size"   : self.getSizeStr ( value_ )                                  ,
                 "class"  : self.getClassStr( value_ )                                  ,
                 "detail" : self.shorten( detailStr, self.maxDetailChars )             }


    def getValueStrings( self         ,
                         value_ : Any ) -> tuple[ str, str ] :
        """Short value for the table and full value shown on click."""
        numpy = sys.modules.get( "numpy" )                                      # set only if the script uses numpy; never imported here
        if numpy is not None and isinstance( value_, numpy.ndarray ):
            shortStr = numpy.array2string( value_                   ,
                                           precision      = 4       ,
                                           suppress_small = True    ,
                                           separator      = ", "    ,
                                           threshold      = 20      ,
                                           edgeitems      = 3       ,
                                           max_line_width = 10**6   )
            longStr  = numpy.array2string( value_                   ,
                                           precision      = 6       ,
                                           separator      = ", "    ,
                                           threshold      = 400     ,
                                           edgeitems      = 10      ,
                                           max_line_width = 120     )
            return shortStr, longStr
        if isinstance( value_, float ):                                         # also np.float64 (subclass of float)
            return f"{value_:.6g}", repr( float( value_ ) )
        isNpScalar = numpy is not None and isinstance( value_, numpy.generic )
        if isinstance( value_, ( bool, int, complex ) ) or isNpScalar:
            return str( value_ ), str( value_ )
        if type( value_ ).__repr__ is object.__repr__:                          # no own repr: show the class only
            text = f"<{type( value_ ).__name__}>"
            return text, text
        return self.shortRepr.repr( value_ ), self.longRepr.repr( value_ )


    @staticmethod
    def getSizeStr( value_ : Any ) -> str :
        """Size as in MATLAB: shape 'n×m' for arrays, length for containers, '1' for numbers."""
        try:
            shape = getattr( value_, "shape", None )
            if isinstance( shape, tuple ):
                return "×".join( str( n ) for n in shape ) if shape else "1"
            if isinstance( value_, ( bool, int, float, complex ) ):
                return "1"
            if hasattr( value_, "__len__" ):
                return str( len( value_ ) )
        except Exception:
            pass
        return ""


    @staticmethod
    def getClassStr( value_ : Any ) -> str :
        """Class name; arrays also show their element type (e.g. 'ndarray float64')."""
        className = type( value_ ).__name__
        try:
            shape = getattr( value_, "shape", None )
            dtype = getattr( value_, "dtype", None )
            if dtype is not None and isinstance( shape, tuple ) and len( shape ) > 0:
                return f"{className} {dtype}"
        except Exception:
            pass
        return className


    @staticmethod
    def shorten( text_     : str ,
                 maxChars_ : int ) -> str :
        """Cut a text to maxChars_ characters and mark the cut with an ellipsis."""
        if len( text_ ) <= maxChars_:
            return text_
        return text_[ : maxChars_ - 1 ] + "…"


def main( ) -> None :
    """Start IPython, run the script once and hand the terminal over to the interactive shell."""
    if len( sys.argv ) != 4:
        print( "usage: python runner.py <varsFilePath> <rootDir> <scriptPath>" )
        return
    varsFilePath, rootDir, scriptPath = sys.argv[ 1 : 4 ]
    crashLog = open( Path( varsFilePath ).with_suffix( ".crash.txt" ), "w", encoding = "utf-8" )     # stays open until the process ends
    faulthandler.enable( file = crashLog )                                      # Python stack of a hard crash; the extension shows it

    try:
        from IPython.terminal.ipapp import TerminalIPythonApp
    except ImportError:
        print( f"IPython is not installed for {sys.executable}." )
        print(  "Install it with:  python -m pip install ipython" )
        input(  "Press Enter to close this terminal." )
        return

    # IPython adds the packages of $VIRTUAL_ENV to sys.path; ignore it if it belongs to another interpreter
    virtualEnv = os.environ.get( "VIRTUAL_ENV" )
    if virtualEnv and os.path.normcase( os.path.abspath( virtualEnv ) ) != os.path.normcase( sys.prefix ):
        del os.environ[ "VIRTUAL_ENV" ]
    warnings.filterwarnings( "ignore", message = "Attempting to work in a virtualenv" )     # false alarm for conda environments
    sys.argv = sys.argv[ : 1 ]                                                  # the script must not see our arguments
    app      = TerminalIPythonApp.instance( )
    app.initialize( argv = [ "--no-banner", "--no-confirm-exit" ] )
    session  = WorkspaceSession( shell_        = app.shell    ,
                                 varsFilePath_ = varsFilePath ,
                                 rootDir_      = rootDir      )
    app.shell.run_cell( f'%wsrun "{Path( scriptPath ).as_posix( )}"', store_history = True )
    app.start( )
    return


if __name__ == "__main__":
    main( )
