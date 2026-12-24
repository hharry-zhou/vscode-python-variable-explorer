"""Checks of python/runner.py: runs small scripts in it and types commands at the IPython prompt.

Prints every result next to the expected value; exit code 1 if one differs.

Run:  python tests/test_runner.py [group]      (needs IPython and NumPy; the checks of DataFrames need pandas)
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from   pathlib           import Path
from   typing            import Any

runnerPath = Path( __file__ ).resolve( ).parents[ 1 ] / "python" / "runner.py"
results    = [ ]                                                    # True / False of every check


def check( text_     : str ,
           result_   : Any ,
           expected_ : Any ) -> None :
    """Print a result next to its expected value."""
    results.append( result_ == expected_ )
    print( f"{'ok    ' if results[ -1 ] else 'FAILED'} {text_}: {result_!r}   expected: {expected_!r}" )
    return


def runSession( workDir_  : Path      ,
                script_   : str       ,
                commands_ : list[ str ] ) -> tuple[ dict[ str, dict ], str, int ] :
    """Run a script and then commands in the runner; returns the variables of the table, the output and the exit code."""
    varsFilePath = workDir_ / "vars.json"
    process      = subprocess.run( [ sys.executable, str( runnerPath ), varsFilePath.as_posix( ), workDir_.as_posix( ), ( workDir_ / script_ ).as_posix( ) ] ,
                                   input    = "\n".join( commands_ + [ "exit", "" ] )                                    ,
                                   stdout   = subprocess.PIPE                                                            ,
                                   stderr   = subprocess.STDOUT                                                          ,
                                   cwd      = workDir_                                                                   ,
                                   env      = dict( os.environ, IPYTHONDIR = str( workDir_ / "ipython" ), PYTHONIOENCODING = "utf-8" ) ,
                                   encoding = "utf-8"                                                                    ,
                                   timeout  = 120                                                                        )
    output       = re.sub( r"\x1b\[[0-9;]*m", "", process.stdout )      # without colour codes
    variables    = json.loads( varsFilePath.read_text( encoding = "utf-8" ) )[ "vars" ]
    return { v[ "name" ] : v for v in variables }, output, process.returncode


mainScript = '''
import sys, weakref
import numpy as np
import helper

limit    = 5
oldModel = getattr( sys, "oldModel", None )
released = oldModel is None or oldModel( ) is None

class Model: pass

def main( nRows = 2 ) -> int :
    """Text of main."""
    matrix = np.zeros( ( nRows, 3 ) )
    names  = [ "left", "right" ]
    value  = helper.value
    model  = Model( )
    _temp  = 1
    sys.oldModel = weakref.ref( model )
    if nRows > 100:
        raise ValueError( "too many rows" )
    late   = 1
    return 0

if __name__ == "__main__":
    print( "script started" )
    sys.exit( main( ) )
'''


funcScript = '''
import functools, os, pickle, weakref
import numpy as np

class Model: pass

def calcSquare( x ):
    """Text of calcSquare."""
    square = x**2
    values = np.full( 3, x )
    _temp  = 1
    return square

def useObject( ):
    model = Model( )
    func  = lambda : 1
    return weakref.ref( model )

def writeFile( ):
    file = open( "out.txt", "w" )
    file.write( "text" )

def fail( ):
    before = 1
    raise ValueError( "wrong value" )

def countUp( ):
    number = 1
    yield number

@functools.lru_cache
def cached( x ):
    y = x
    return y

def neverCalled( ):
    z = 1

def noVars( ):
    pass

def main( ):
    total = 0
    for i in range( 1000 ):
        total += calcSquare( i )
    released = useObject( )( ) is None
    writeFile( )
    fileSize = os.path.getsize( "out.txt" )
    numbers  = list( countUp( ) ) + [ cached( 2 ) ]
    hookCopy = pickle.loads( pickle.dumps( __wsLocalVarsHook__ ) )( "calcSquare" )
    noVars( )
    fail( )

main( )
'''


matrixScript = '''
import numpy as np
small  = np.array( [ [ 0.5, -1.25, 0 ], [ 0, 3, 2e-9 ] ] )
large  = np.diag( [ 2.5e9, 3.4 ] )
ints   = np.array( [ [ 1, -20 ] ] )
m20    = np.random.default_rng( 0 ).normal( size = ( 20, 20 ) )
m100   = np.random.default_rng( 0 ).normal( size = ( 100, 100 ) )
long   = np.ones( ( 1000, 3 ) )
vector = np.random.default_rng( 0 ).normal( size = 400 ) * 1e-5
cube   = np.zeros( ( 2, 2, 2 ) )
empty  = np.zeros( ( 0, 3 ) )
'''


editScript = '''
import numpy as np
number   = 1 / 3
missing  = float( "nan" )
text     = "it's\\n{number}"
flag     = True
npNumber = np.float32( 0.1 )
names    = { "b" : [ 1, None ], "a" : ( 2.5, "x" ) }
objects  = [ np.zeros( 2 ) ]
longList = list( range( 1000 ) )
matrix   = np.array( [ [ 1 / 3, np.nan ], [ 0, 1e-9 ] ] )
vector   = np.arange( 3 )
words    = np.array( [ "ab", "c" ] )
fixed    = np.zeros( 2 )
fixed.flags.writeable = False
def func( ):
    local  = 1
    values = np.zeros( 2 )
func( )
'''


frameScript = '''
import numpy  as np
import pandas as pd
frame  = pd.DataFrame( { "time"  : [ 0.5, 1 / 3, np.nan ]                                ,
                         "name"  : [ "a", None, "c" ]                                    ,
                         "day"   : pd.to_datetime( [ "2024-01-01", "2024-01-02", None ] ),
                         "f32"   : np.array( [ 0.1, 0.2, 0.3 ], dtype = np.float32 )     ,
                         "dtype" : [ 1, 2, 3 ]                                           } )
series = pd.Series( [ 1, 2 ], index = pd.date_range( "2024-01-01", periods = 2, name = "date" ) )
multi  = pd.DataFrame( np.eye( 2 ), index = pd.MultiIndex.from_tuples( [ ( "a", 1 ), ( "b", 2 ) ] ), columns = [ "x", "x" ] )
large  = pd.DataFrame( np.zeros( ( 1000, 60 ) ) )
empty  = pd.DataFrame( { "x" : [ ] } )
none   = pd.DataFrame( )
'''


def runFuncSession( workDir_  : Path        ,
                    script_   : str         ,
                    commands_ : list[ str ] ) -> tuple[ dict[ str, dict ], dict[ str, dict ], str ] :
    """Like runSession; returns the variables of the table, the sections of the functions and the output."""
    variables, output, _ = runSession( workDir_, script_, commands_ )
    functions            = json.loads( ( workDir_ / "vars.json" ).read_text( encoding = "utf-8" ) )[ "functions" ]
    return variables, { f[ "name" ] : dict( calls = f[ "calls" ], vars = { v[ "name" ] : v[ "value" ] for v in f[ "vars" ] } ) for f in functions }, output


def getEditCommand( var_  : dict       ,
                    text_ : str        ,
                    row_  : int  = 0   ,
                    col_  : int  = 0   ) -> str :
    """The command typed by the extension (see editValue in extension.js)."""
    if "edit" in var_:
        return var_[ "edit" ][ "command" ].replace( "{}", text_ )
    matrix = var_[ "matrix" ]
    key    = "castCommand" if col_ in matrix.get( "castCols", [ ] ) else "command"
    return matrix[ key ].replace( "{row}", str( row_ ) ).replace( "{col}", str( col_ ) ).replace( "{}", text_ )


def getExactCommands( var_ : dict ) -> list[ str ] :
    """Commands that assign the exact value of every shown cell again."""
    matrix = var_[ "matrix" ]
    return [ getEditCommand( var_, 'float("nan")' if text == "nan" else text, row, col ) for row, texts in zip( matrix[ "rows" ], matrix[ "edits" ] )
                                                                                          for col, text  in zip( matrix[ "cols" ], texts            ) ]


def createScripts( workDir_ : Path ) -> None :
    """Scripts used by several groups of checks."""
    ( workDir_ / "helper.py" ).write_text( "value = 1\n"                                    , encoding = "utf-8"     )
    ( workDir_ / "demo.py"   ).write_text( mainScript                                       , encoding = "utf-8"     )
    ( workDir_ / "error.py"  ).write_text( mainScript.replace( "nRows = 2", "nRows = 101" ) , encoding = "utf-8"     )
    ( workDir_ / "other.py"  ).write_text( "x = 1.5\n"                                      , encoding = "utf-8-sig" )     # with BOM
    ( workDir_ / "syntax.py" ).write_text( "def main( :\n"                                  , encoding = "utf-8"     )
    return


def checkMain( workDir_ : Path ) -> None :
    """Local variables of main( ), repeated runs and errors."""
    demoRun = f'%wsrun "{( workDir_ / "demo.py" ).as_posix( )}"'
    print( "--- script with main( )" )
    variables, output, exitCode = runSession( workDir_, "demo.py", [ ] )
    check( "names"             , sorted( variables ), [ "late", "limit", "matrix", "model", "nRows", "names", "oldModel", "released", "value" ] )
    check( "matrix size, class", ( variables[ "matrix" ][ "size" ], variables[ "matrix" ][ "class" ] ), ( "2×3", "ndarray float64" ) )
    check( "names value"       , variables[ "names" ][ "value" ], "['left', 'right']" )
    check( "model value"       , variables[ "model" ][ "value" ], "<Model>"           )
    check( "output"            , "script started" in output     , True                )
    check( "exit code"         , exitCode                       , 0                   )

    print( "--- run again after editing a module" )
    variables, output, _ = runSession( workDir_, "demo.py", [ 'open( "helper.py", "w" ).write( "value = 222\\n" )', "typed = 42", demoRun ] )
    check( "value of the edited module"          , variables[ "value"    ][ "value" ], "222"  )
    check( "typed variable stays"                , variables[ "typed"    ][ "value" ], "42"   )
    check( "objects of the last main( ) released", variables[ "released" ][ "value" ], "True" )

    print( "--- error in main( )" )
    variables, output, _ = runSession( workDir_, "error.py", [ ] )
    check( "variables up to the error"    , "matrix" in variables and "late" not in variables, True  )
    check( "traceback shows the error"    , "ValueError: too many rows" in output            , True  )
    check( "traceback without runner code", "runner.py" in output                            , False )
    return


def checkFunctions( workDir_ : Path ) -> None :
    """Sections with the local variables of functions."""
    print( "--- local variables of functions" )
    ( workDir_ / "func.py"  ).write_text( funcScript                                                        , encoding = "utf-8" )
    ( workDir_ / "numba.py" ).write_text( "def f( ):\n    a = 1\nif False:\n    import numba\nf( )\n"       , encoding = "utf-8" )
    variables, functions, output = runFuncSession( workDir_, "func.py", [ ] )
    check( "functions, in the order of the script" , list( functions )                                      , [ "calcSquare", "useObject", "writeFile", "fail" ] )
    check( "calcSquare: calls and last values"     , functions[ "calcSquare" ]                              , { "calls" : 1000, "vars" : { "square" : "998001", "values" : "[999, 999, 999]", "x" : "999" } } )
    check( "object released at the end of the call", ( variables[ "released" ][ "value" ], functions[ "useObject" ][ "vars" ] ), ( "True", { "model" : "<Model>" } ) )
    check( "file closed at the end of the call"    , variables[ "fileSize" ][ "value" ]                     , "4"                  )
    check( "function with an error"                , functions[ "fail" ]                                    , { "calls" : 1, "vars" : { "before" : "1" } } )
    check( "generator and decorated function work" , variables[ "numbers" ][ "value" ]                      , "[1, 2]"             )
    check( "pickled hook has no effect"            , variables[ "hookCopy" ][ "value" ]                     , "'calcsquare'"       )
    check( "main table without function variables" , "square" in variables                                  , False                )
    check( "error message, no runner code"         , ( "ValueError: wrong value" in output, "runner.py" in output ), ( True, False ) )
    variables, functions, output = runFuncSession( workDir_, "func.py", [ "result = calcSquare( 5 )" ] )
    check( "call at the prompt"                    , ( functions[ "calcSquare" ][ "calls" ], functions[ "calcSquare" ][ "vars" ][ "square" ], "fail" in functions ), ( 1001, "25", True ) )
    variables, functions, output = runFuncSession( workDir_, "func.py", [ "%reset -f" ] )
    check( "clear workspace: variables, functions" , ( variables, functions )                               , ( { }, { } )         )
    variables, functions, output = runFuncSession( workDir_, "func.py", [ f'%wsrun "{( workDir_ / "other.py" ).as_posix( )}"' ] )
    check( "another script removes the functions"  , functions                                              , { }                  )
    variables, functions, output = runFuncSession( workDir_, "numba.py", [ ] )
    check( "script with numba: no hook"            , functions                                              , { }                  )
    return


def checkMatrices( workDir_ : Path ) -> None :
    """Tables of arrays."""
    print( "--- matrices" )
    ( workDir_ / "matrix.py" ).write_text( matrixScript, encoding = "utf-8" )
    variables, output, _ = runSession( workDir_, "matrix.py", [ ] )
    matrix               = lambda name : variables[ name ].get( "matrix" )
    tablePart            = lambda name : { key : matrix( name )[ key ] for key in ( "rows", "cols", "cells" ) }
    check( "table of a matrix"                  , tablePart( "small" ), { "rows" : [ 0, 1 ], "cols" : [ 0, 1, 2 ], "cells" : [ [ "0.50", "-1.25", "0.00" ], [ "0.00", "3.00", "2.00e-09" ] ] } )
    check( "large numbers: with exponent"       , matrix( "large"  )[ "cells" ][ 0 ]               , [ "2.5e+09", "0.0e+00" ]   )
    check( "integers"                           , matrix( "ints"   )[ "cells" ]                    , [ [ "1", "-20" ] ]         )
    check( "20×20: complete"                    , ( len( matrix( "m20" )[ "rows" ] ), len( matrix( "m20" )[ "cells" ][ 19 ] ) ), ( 20, 20 ) )
    check( "1000×3: first and last rows"        , [ matrix( "long" )[ "rows" ][ i ] for i in ( 0, 99, 100, 199 ) ], [ 0, 99, 900, 999 ] )
    check( "100×100: shown rows and columns"    , ( len( matrix( "m100" )[ "rows" ] ), len( matrix( "m100" )[ "cols" ] ) ), ( 50, 40 ) )
    check( "3 axes, empty: no table"            , [ matrix( name ) for name in ( "cube", "empty" ) ], [ None ] * 2              )
    check( "vector: complete, as a column"      , ( len( matrix( "vector" )[ "rows" ] ), matrix( "vector" )[ "cols" ] ), ( 400, [ 0 ] ) )
    return


def checkEditing( workDir_ : Path ) -> None :
    """Exact values and commands for editing."""
    print( "--- edit values" )
    ( workDir_ / "edit.py" ).write_text( editScript, encoding = "utf-8" )
    first, functions, output = runFuncSession( workDir_, "edit.py", [ ] )
    editText                 = lambda name : first[ name ].get( "edit", { } ).get( "text" )
    check( "exact texts"                        , [ editText( name ) for name in ( "number", "missing", "text", "flag", "npNumber", "names" ) ],
                                                  [ "0.3333333333333333", "nan", '"it\'s\\n{number}"', "True", "0.1", "{'b': [1, None], 'a': (2.5, 'x')}" ] )
    check( "exact texts of cells"               , first[ "matrix" ][ "matrix" ][ "edits" ]                                  , [ [ "0.3333333333333333", "nan" ], [ "0.0", "1e-09" ] ] )
    check( "not editable: other or long objects", [ editText( name ) for name in ( "objects", "longList" ) ]                , [ None, None ]    )
    check( "not editable: read-only array"      , [ key in first[ "fixed" ][ "matrix" ] for key in ( "command", "edits" ) ] , [ False, False ]  )
    funcVars = { v[ "name" ] : v for v in json.loads( ( workDir_ / "vars.json" ).read_text( encoding = "utf-8" ) )[ "functions" ][ 0 ][ "vars" ] }
    check( "not editable: function variables"   , ( "edit" in funcVars[ "local" ], "edits" in funcVars[ "values" ][ "matrix" ] ), ( False, False ) )
    commands = [ getEditCommand( first[ "number" ], "number * 3" ), getEditCommand( first[ "npNumber" ], "0.25" ), getEditCommand( first[ "text" ], "'new {number} $flag'" ) ,
                 getEditCommand( first[ "matrix" ], "2**0.5", 1, 0 ), getEditCommand( first[ "vector" ], "-7", 2 ), getEditCommand( first[ "words" ], "'d'", 1 ) ]
    check( "commands"                           , commands, [ "number = number * 3", "npNumber = type(npNumber)(0.25)", "text = 'new {number} $flag'", "matrix[1, 0] = 2**0.5", "vector[2] = -7", "words[1] = 'd'" ] )
    after, _, output = runFuncSession( workDir_, "edit.py", commands )
    check( "new values"                         , [ after[ name ][ "value" ] for name in ( "number", "npNumber", "text", "vector", "words" ) ], [ "1", "0.25", "'new {number} $flag'", "[ 0, 1, -7]", "['ab', 'd']" ] )
    check( "new value of a cell, exact"         , after[ "matrix" ][ "matrix" ][ "edits" ][ 1 ][ 0 ]                        , "1.4142135623730951" )
    check( "type stays"                         , after[ "npNumber" ][ "class" ]                                            , "float32"            )
    after, _, output = runFuncSession( workDir_, "edit.py", getExactCommands( first[ "matrix" ] ) + [ getEditCommand( first[ "names" ], editText( "names" ) ), "result = 1" ] )
    check( "exact texts give the same values"   , [ after[ name ] == first[ name ] for name in ( "matrix", "names" ) ]      , [ True, True ]       )
    for command, error in ( ( "number = unknown", "NameError: name 'unknown' is not defined" ), ( "number = 5 5", "SyntaxError" ), ( "number = 2", "" ) ):
        runSession( workDir_, "edit.py", [ command, 'import shutil; shutil.copy( "vars.json", "copy.json" )' ] )
        data = json.loads( ( workDir_ / "copy.json" ).read_text( encoding = "utf-8" ) )
        check( f"command and error: {command}"  , ( data[ "command" ], data[ "error" ][ : len( error ) or None ] )          , ( command, error )   )
    return


def checkFrames( workDir_ : Path ) -> None :
    """Tables and editing of DataFrames and Series."""
    if importlib.util.find_spec( "pandas" ) is None:
        print( "--- DataFrames: SKIPPED, pandas is not installed" )
        return
    print( "--- DataFrames" )
    ( workDir_ / "frame.py" ).write_text( frameScript, encoding = "utf-8" )
    first, _, output = runFuncSession( workDir_, "frame.py", [ ] )
    frame            = first[ "frame" ][ "matrix" ]
    check( "short values"            , [ first[ name ][ "value" ] for name in ( "frame", "series" ) ]                    , [ "columns: time, name, day, f32, dtype", "[1, 2]" ] )
    check( "size, class"             , ( first[ "frame" ][ "size" ], first[ "frame" ][ "class" ] )                       , ( "3×5", "DataFrame" ) )
    check( "labels"                  , ( frame[ "rowLabels" ], frame[ "colLabels" ] )                                    , ( [ "0", "1", "2" ], [ "time", "name", "day", "f32", "dtype" ] ) )
    check( "cells"                   , frame[ "cells" ][ 0 ]                                                             , [ "0.500000", "a", "2024-01-01", "0.1", "1" ] )
    check( "missing values"          , [ frame[ "cells" ][ 2 ][ 0 ], frame[ "cells" ][ 2 ][ 2 ] ]                        , [ "nan", "NaT" ]       )
    check( "dates as labels"         , ( first[ "series" ][ "matrix" ][ "rowLabels" ], first[ "series" ][ "matrix" ][ "corner" ] ), ( [ "2024-01-01", "2024-01-02" ], "date" ) )
    check( "MultiIndex, equal names" , ( first[ "multi" ][ "matrix" ][ "rowLabels" ], first[ "multi" ][ "matrix" ][ "colLabels" ] ), ( [ "a, 1", "b, 2" ], [ "x", "x" ] ) )
    check( "1000×60: shown part"     , ( len( first[ "large" ][ "matrix" ][ "rows" ] ), len( first[ "large" ][ "matrix" ][ "cols" ] ) ), ( 50, 40 ) )
    check( "no rows, no columns"     , ( first[ "empty" ][ "matrix" ][ "colLabels" ], "matrix" in first[ "none" ] )      , ( [ "x" ], False )     )
    compare = "same = frame.equals( old ) and list( frame.dtypes ) == list( old.dtypes )"
    after, _, output = runFuncSession( workDir_, "frame.py", [ "old = frame.copy( )" ] + getExactCommands( first[ "frame" ] ) + [ compare ] )
    check( "exact texts give the same values", after[ "same" ][ "value" ]                                                , "True"                 )
    commands = [ getEditCommand( first[ "frame"  ], "2.5"         , 2, 0 ), getEditCommand( first[ "frame"  ], "'new'", 1, 1 ),
                 getEditCommand( first[ "frame"  ], "'2025-05-05'", 0, 2 ), getEditCommand( first[ "frame"  ], "0.7"  , 0, 3 ),
                 getEditCommand( first[ "series" ], "9"           , 1    ), getEditCommand( first[ "multi"  ], "5"    , 0, 1 ) ]
    after, _, output = runFuncSession( workDir_, "frame.py", commands )
    cells            = after[ "frame" ][ "matrix" ][ "cells" ]
    check( "new values"              , ( cells[ 2 ][ 0 ], cells[ 1 ][ 1 ], cells[ 0 ][ 2 ], cells[ 0 ][ 3 ], after[ "series" ][ "value" ] ), ( "2.500000", "new", "2025-05-05", "0.7", "[1, 9]" ) )
    check( "column types stay"       , after[ "frame" ][ "matrix" ][ "colTitles" ]                                       , frame[ "colTitles" ]   )
    check( "equal column names: right column", [ row[ 1 ] for row in after[ "multi" ][ "matrix" ][ "edits" ] ]           , [ "5.0", "1.0" ]       )
    return


def checkOther( workDir_ : Path ) -> None :
    """Other scripts, clearing the workspace, syntax errors."""
    print( "--- other cases" )
    variables, output, _ = runSession( workDir_, "demo.py", [ f'%wsrun "{( workDir_ / "other.py" ).as_posix( )}"' ] )
    check( "another script removes the variables of main( )", ( "matrix" in variables, variables[ "x" ][ "value" ] ), ( False, "1.5" ) )
    variables, output, _ = runSession( workDir_, "demo.py", [ "%reset -f" ] )
    check( "clear workspace", variables, { } )
    ( workDir_ / "otherEnv" / "Lib" / "site-packages" ).mkdir( parents = True )
    os.environ[ "VIRTUAL_ENV" ] = str( workDir_ / "otherEnv" )
    variables, output, _        = runSession( workDir_, "other.py", [ "import sys", "foreign = [ p for p in sys.path if 'otherEnv' in p ]" ] )
    del os.environ[ "VIRTUAL_ENV" ]
    check( "packages of another virtual environment are ignored", variables[ "foreign" ][ "value" ], "[]" )
    variables, output, exitCode = runSession( workDir_, "syntax.py", [ "y = 2" ] )
    check( "syntax error is reported, prompt stays open", ( "SyntaxError" in output, sorted( variables ), exitCode ), ( True, [ "y" ], 0 ) )
    return


groups = { "main"      : checkMain      ,
           "functions" : checkFunctions ,
           "matrices"  : checkMatrices  ,
           "editing"   : checkEditing   ,
           "frames"    : checkFrames    ,
           "other"     : checkOther     }


def main( ) -> None :
    """Run the group of checks given as argument; without argument all groups at the same time, each in its own process."""
    if len( sys.argv ) > 1:
        with tempfile.TemporaryDirectory( ignore_cleanup_errors = True ) as tmpDir:
            workDir = Path( tmpDir ).resolve( )
            createScripts( workDir )
            groups[ sys.argv[ 1 ] ]( workDir )
        sys.exit( 0 if all( results ) else 1 )

    env       = dict( os.environ, PYTHONIOENCODING = "utf-8" )
    processes = { name : subprocess.Popen( [ sys.executable, __file__, name ], stdout = subprocess.PIPE, stderr = subprocess.STDOUT, env = env, encoding = "utf-8" )
                  for name in groups }
    outputs   = { name : process.communicate( )[ 0 ] for name, process in processes.items( ) }
    print( "\n".join( outputs.values( ) ) )
    failed    = [ name for name, process in processes.items( ) if process.returncode != 0 ]
    print( f"FAILED groups: {', '.join( failed )}" if failed else "all checks passed" )
    sys.exit( 1 if failed else 0 )


if __name__ == "__main__":
    main( )
