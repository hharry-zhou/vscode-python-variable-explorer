"""Workspace runner of the VS Code extension "Variable Explorer for Python Scripts".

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
The other functions of the script get the same hook; their local variables at the end of the last
call appear in a section of their own and are not copied into the shell.
"""
import ast
import faulthandler
import inspect
import json
import operator
import os
import reprlib
import sys
import time
import types
import warnings
import weakref
from   pathlib           import Path
from   typing            import Any


class LocalVarsHook:
    """Called at the end of the functions of the script (see WorkspaceSession.compileScript); keeps the local variables of the last call.

    Python would release the objects at the end of the call, and scripts may rely on that (e.g. a file
    that is written when it is closed). Only plain data is therefore kept until the end of the run;
    other objects are referenced weakly.
    """
    # Constants
    skipped     = 1                                     # type modes: functions, modules, classes (never shown)
    kept        = 2                                     # plain data
    weak        = 3                                     # other objects: weak reference
    hiddenTypes = ( type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType )
    plainTypes  = ( int, float, complex, str, bytes, bytearray, type( None ), list, tuple, dict, set, frozenset )

    # Member variables
    mainVars    : dict[ str, Any ]                      # local variables of main( ), if called from the top level
    funcVars    : dict[ str, dict[ str, tuple ] ]       # function -> variable -> ( type mode, value or weak reference, type )
    funcCalls   : dict[ str, int ]                      # function -> number of calls
    typeModes   : dict[ type, int ]                     # cache of getTypeMode


    # Methods
    def __init__( self ) -> None :
        # Init variables
        self.mainVars  = { }
        self.funcVars  = { }
        self.funcCalls = { }
        self.typeModes = { }
        return


    def __call__( self            ,
                  funcName_ : str ) -> None :
        """Read the local variables of the calling function; an error here must never reach the script."""
        try:
            funcFrame = sys._getframe( 1 )
            if funcName_ == "main" and self.isTopLevel( funcFrame.f_back ):
                self.mainVars = { name : value for name, value in funcFrame.f_locals.items( ) if not name.startswith( "_" ) }
                return
            typeModes = self.typeModes
            heldVars  = { }
            for name, value in funcFrame.f_locals.items( ):
                type_ = type( value )
                mode  = typeModes.get( type_ ) or self.getTypeMode( type_ )
                if mode == 2:                                                   # kept (number: fast, runs in every call)
                    heldVars[ name ] = ( mode, value, type_ )
                elif mode == 3:                                                 # weak
                    heldVars[ name ] = ( mode, weakref.ref( value ), type_ )
            self.funcVars [ funcName_ ] = heldVars
            self.funcCalls[ funcName_ ] = self.funcCalls.get( funcName_, 0 ) + 1
        except Exception:
            pass
        return


    def __reduce__( self ) -> tuple :
        """Pickle as a function without effect: functions of the script may be sent to other processes (joblib, cloudpickle)."""
        return operator.methodcaller, ( "lower", )                              # hook( name )  ->  name.lower( )


    @staticmethod
    def isTopLevel( frame_ : types.FrameType | None ) -> bool :
        """True for the top level of a script and for the IPython prompt."""
        codeName = "" if frame_ is None else frame_.f_code.co_name
        return codeName == "<module>" or codeName.startswith( "<cell line" )


    def getTypeMode( self         ,
                     type_ : type ) -> int :
        """How values of a type are kept."""
        modName = ( getattr( type_, "__module__", None ) or "" ).split( "." )[ 0 ]
        if issubclass( type_, self.hiddenTypes ):
            mode = self.skipped
        elif issubclass( type_, self.plainTypes ) or ( modName in ( "numpy", "pandas" ) and type_.__name__ != "memmap" ):
            mode = self.kept
        else:
            mode = self.weak if type_.__weakrefoffset__ else self.kept          # e.g. datetime has no weak references
        self.typeModes[ type_ ] = mode
        return mode


    def clear( self ) -> None :
        """Forget all calls."""
        self.mainVars  = { }
        self.funcVars  = { }
        self.funcCalls = { }
        return


class WorkspaceSession:
    """Hooks into an IPython shell: the %wsrun magic and a summary of the user variables after every cell."""
    # Constants
    maxValueChars   = 150                               # length of the value shown in the table
    maxDetailChars  = 4000                              # length of the full value (shown on click)
    maxArrayChars   = 20000                             # the same for arrays, whose number of elements is limited anyway
    maxMatrixCells  = 2000                              # matrix table (shown on click): larger ones show the first and last rows and columns
    maxMatrixCols   = 40
    maxMatrixRows   = 200
    writeRetries    = 5                                 # attempts to replace the vars file (Windows file locks)
    hookName        = "__wsLocalVarsHook__"             # global name of the hook called at the end of the functions of the script

    # Member variables
    shell           : Any                               # IPython TerminalInteractiveShell
    varsFilePath    : Path
    rootDir         : str                               # normalised; modules below it are re-imported on every run
    addedSysPath    : str          | None               # script folder put on sys.path by the last run
    shortRepr       : reprlib.Repr | None               # formatter of the table value
    longRepr        : reprlib.Repr | None               # formatter of the full value
    localVarsHook   : LocalVarsHook
    funcNames       : list[ str ]                       # functions of the script with the hook, in the order of their definition
    funcSummaries   : dict[ str, list ]                 # function -> table rows of the local variables of its last call
    mainVarIds      : dict[ str, int ]                  # name -> id of the variables copied from main( ); ids only, to keep no object alive


    # Methods
    def __init__( self                  ,
                  shell_        : Any   ,
                  varsFilePath_ : str   ,
                  rootDir_      : str   ) -> None :
        # Init variables
        self.shell         = shell_
        self.varsFilePath  = Path( varsFilePath_ )
        self.rootDir       = os.path.normcase( os.path.abspath( rootDir_ ) )
        self.addedSysPath  = None
        self.shortRepr     = None
        self.longRepr      = None
        self.localVarsHook = LocalVarsHook( )
        self.funcNames     = [ ]
        self.funcSummaries = { }
        self.mainVarIds    = { }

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
        self.clearFuncVars    ( )
        self.removeUserModules( scriptDir )
        self.setScriptSysPath ( scriptDir )
        self.shell.find_line_magic( "run" )( '"' + scriptPath + '"', runner = self.execScript )
        return


    def execScript( self                        ,
                    fileName_   : str           ,
                    globals_    : dict          ,
                    locals_     : dict          ,
                    exit_ignore : bool  = False ) -> None :
        """Execution function for %run: like IPython's safe_execfile, but with the hook at the end of the functions."""
        __tracebackhide__ = "__ipython_bottom__"                                # IPython: hide this frame in tracebacks
        code              = None
        try:
            code = self.compileScript( fileName_ )
        except Exception:                                                       # e.g. syntax error: reported by IPython below
            pass
        if code is None:
            self.shell.safe_execfile( fileName_, globals_, locals_, exit_ignore = exit_ignore )
            return
        globals_[ self.hookName ] = self.localVarsHook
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
        """Compile a script; the body of its functions becomes  try: <body> finally: <hook>( "<name>" ). Line numbers stay unchanged."""
        filePath       = Path( fileName_ ).resolve( )
        tree           = ast.parse( filePath.read_bytes( ), filename = str( filePath ) )
        usesNumba      = self.importsNumba( tree )
        self.funcNames = [ ]
        for node in tree.body:
            if not isinstance( node, ast.FunctionDef ):
                continue
            if node.name == "main" or not ( usesNumba or node.decorator_list or self.isGenerator( node ) ):
                self.addHookCall( node )
                if node.name not in self.funcNames:
                    self.funcNames.append( node.name )
        return compile( tree, str( filePath ), "exec", dont_inherit = True )


    def addHookCall( self                    ,
                     node_ : ast.FunctionDef ) -> None :
        """Put the body of a function into try/finally with the hook at the end."""
        nDoc     = 0 if ast.get_docstring( node_, clean = False ) is None else 1     # the docstring stays the first statement
        if len( node_.body ) == nDoc:
            return
        hookCall = ast.Expr( ast.Call( func     = ast.Name( self.hookName, ast.Load( ) ) ,
                                       args     = [ ast.Constant( node_.name ) ]         ,
                                       keywords = [ ]                                    ) )
        tryStmt  = ast.Try( body      = node_.body[ nDoc : ] ,
                            handlers  = [ ]                  ,
                            orelse    = [ ]                  ,
                            finalbody = [ hookCall ]         )
        ast.copy_location( tryStmt , node_.body[ nDoc ] )
        ast.copy_location( hookCall, node_.body[ -1 ]   )
        ast.fix_missing_locations( tryStmt )
        node_.body = node_.body[ : nDoc ] + [ tryStmt ]
        return


    @staticmethod
    def importsNumba( tree_ : ast.Module ) -> bool :
        """True if the script imports numba, which cannot compile functions containing the hook."""
        for node in ast.walk( tree_ ):
            modNames = [ ]
            if isinstance( node, ast.Import ):
                modNames = [ alias.name for alias in node.names ]
            elif isinstance( node, ast.ImportFrom ):
                modNames = [ node.module or "" ]
            if any( modName.split( "." )[ 0 ] == "numba" for modName in modNames ):
                return True
        return False


    @staticmethod
    def isGenerator( node_ : ast.FunctionDef ) -> bool :
        """True if the function itself contains yield; functions defined inside it do not count."""
        nodes = list( node_.body )
        while nodes:
            node = nodes.pop( )
            if isinstance( node, ( ast.Yield, ast.YieldFrom ) ):
                return True
            if not isinstance( node, ( ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef ) ):
                nodes.extend( ast.iter_child_nodes( node ) )
        return False


    def addMainVars( self ) -> None :
        """Copy the captured local variables of main( ) into the shell; they replace variables of the same name."""
        mainVars = self.localVarsHook.mainVars
        self.shell.user_ns.update( mainVars )
        self.mainVarIds.update( { name : id( value ) for name, value in mainVars.items( ) } )
        self.localVarsHook.mainVars = { }
        return


    def addFuncVars( self ) -> None :
        """Convert the local variables of the functions to table rows and release the objects."""
        funcVars                    = self.localVarsHook.funcVars
        self.localVarsHook.funcVars = { }
        for funcName, heldVars in funcVars.items( ):
            summaries = [ ]
            for name in sorted( heldVars, key = str.lower ):
                mode, value, type_ = heldVars[ name ]
                if name.startswith( "_" ):
                    continue
                if mode == LocalVarsHook.weak:
                    value = value( )
                    if value is None:                                           # released at the end of the call
                        text = f"<{type_.__name__}>"
                        summaries.append( { "name"   : name                                         ,
                                            "value"  : text                                         ,
                                            "size"   : ""                                           ,
                                            "class"  : type_.__name__                               ,
                                            "detail" : text + "  (released at the end of the call)" } )
                        continue
                if self.isDataValue( value ):
                    summaries.append( self.getVarSummary( name, value ) )
            self.funcSummaries[ funcName ] = summaries
        return


    def clearFuncVars( self ) -> None :
        """Remove the local variables of the functions."""
        self.localVarsHook.clear( )
        self.funcNames     = [ ]
        self.funcSummaries = { }
        return


    def getFuncSummaries( self ) -> list[ dict[ str, Any ] ] :
        """Name, number of calls and local variables of the called functions; without functions that have no variables."""
        return [ { "name"  : funcName                                  ,
                   "calls" : self.localVarsHook.funcCalls[ funcName ]  ,
                   "vars"  : self.funcSummaries[ funcName ]            }
                 for funcName in self.funcNames if self.funcSummaries.get( funcName ) ]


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
            command = getattr( getattr( result_, "info", None ), "raw_cell", None ) or ""
            if command.strip( ).startswith( "%reset" ):                         # Clear Workspace
                self.localVarsHook.clear( )
                self.funcSummaries = { }
            self.addMainVars  ( )
            self.addFuncVars  ( )
            self.writeVarsFile( )
        except Exception as err:
            print( f"[variable explorer] could not write the variables: {err}", file = sys.stderr )
        return


    def writeVarsFile( self ) -> None :
        """Write the summary of all user variables to the vars file (written to a temporary file, then replaced)."""
        data    = { "time"      : time.time( )             ,
                    "vars"      : self.getVarSummaries ( ) ,
                    "functions" : self.getFuncSummaries( ) }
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
                       value_ : Any  ) -> dict[ str, Any ] :
        """Table row of one variable: name, short value, size, class and full value (shown on click; matrices as a table)."""
        numpy    = sys.modules.get( "numpy" )
        isArray  = numpy is not None and isinstance( value_, numpy.ndarray )
        maxChars = self.maxArrayChars if isArray else self.maxDetailChars
        matrix   = None
        try:
            valueStr, detailStr = self.getValueStrings( value_ )
            if isArray:
                matrix = self.getMatrix( value_ )
        except Exception as err:                                                # broken __repr__ of a user object
            valueStr  = f"<repr failed: {type( err ).__name__}>"
            detailStr = valueStr
        summary = { "name"   : name_                                                             ,
                    "value"  : self.shorten( " ".join( valueStr.split( ) ), self.maxValueChars ) ,
                    "size"   : self.getSizeStr ( value_ )                                        ,
                    "class"  : self.getClassStr( value_ )                                        ,
                    "detail" : self.shorten( detailStr, maxChars )                               }
        if matrix is not None:
            summary[ "matrix" ] = matrix
            summary[ "detail" ] = ""
        return summary


    def getMatrix( self         ,
                   value_ : Any ) -> dict[ str, list ] | None :
        """Two-dimensional array as a table: shown row and column indices and the texts of the cells; None for other arrays."""
        numpy = sys.modules[ "numpy" ]
        if type( value_ ) not in ( numpy.ndarray, numpy.memmap ) or value_.ndim != 2 or value_.size == 0 or value_.dtype.names:
            return None
        nRows, nCols = value_.shape
        cols         = self.getShownIndices( nCols, self.maxMatrixCols )
        maxRows      = min( self.maxMatrixRows, self.maxMatrixCells // len( cols ) )
        rows         = self.getShownIndices( nRows, maxRows )
        cells        = numpy.array( value_[ numpy.ix_( rows, cols ) ] ).ravel( )
        isFloat      = cells.dtype.kind == "f"
        isFixed      = True                                                     # fixed number of decimals, no exponents
        if isFloat:
            finite  = numpy.abs( cells[ numpy.isfinite( cells ) ] )
            isFixed = finite.size == 0 or bool( finite.max( ) < 1e6 )
        separator = "\x1f"                                                      # does not occur in the texts
        texts     = numpy.array2string( cells                         ,
                                        precision      = 6             ,
                                        suppress_small = isFixed       ,
                                        separator      = separator     ,
                                        threshold      = sys.maxsize   ,
                                        max_line_width = 10**9         ,
                                        floatmode      = "maxprec_equal" )[ 1 : -1 ].split( separator )
        if len( texts ) != cells.size:
            return None
        texts = [ text.strip( ) for text in texts ]
        if isFloat and isFixed:                                                 # do not show small numbers as 0.000000
            texts = [ f"{cell:.2e}" if cell != 0 and float( text ) == 0 else text for cell, text in zip( cells, texts ) ]
        return { "rows"  : rows                                                                        ,
                 "cols"  : cols                                                                        ,
                 "cells" : [ texts[ i : i + len( cols ) ] for i in range( 0, len( texts ), len( cols ) ) ] }


    @staticmethod
    def getShownIndices( n_        : int ,
                         maxShown_ : int ) -> list[ int ] :
        """All indices of an axis, or the first and the last ones if there are more than maxShown_."""
        if n_ <= maxShown_:
            return list( range( n_ ) )
        nHalf = maxShown_ // 2
        return list( range( nHalf ) ) + list( range( n_ - nHalf, n_ ) )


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
                                           edgeitems      = 10 if value_.ndim < 3 else 3 ,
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
