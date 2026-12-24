"""Checks of python/runner.py: runs small scripts in it and types commands at the IPython prompt.

Prints every result next to the expected value; exit code 1 if one differs.

Run:  python tests/test_runner.py      (needs IPython and NumPy)
"""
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


def runFuncSession( workDir_  : Path        ,
                    script_   : str         ,
                    commands_ : list[ str ] ) -> tuple[ dict[ str, dict ], dict[ str, dict ], str ] :
    """Like runSession; returns the variables of the table, the sections of the functions and the output."""
    variables, output, _ = runSession( workDir_, script_, commands_ )
    functions            = json.loads( ( workDir_ / "vars.json" ).read_text( encoding = "utf-8" ) )[ "functions" ]
    return variables, { f[ "name" ] : dict( calls = f[ "calls" ], vars = { v[ "name" ] : v[ "value" ] for v in f[ "vars" ] } ) for f in functions }, output


def main( ) -> None :
    """Run all checks."""
    with tempfile.TemporaryDirectory( ignore_cleanup_errors = True ) as tmpDir:
        workDir = Path( tmpDir ).resolve( )
        ( workDir / "helper.py" ).write_text( "value = 1\n"                                 , encoding = "utf-8"     )
        ( workDir / "demo.py"   ).write_text( mainScript                                    , encoding = "utf-8"     )
        ( workDir / "error.py"  ).write_text( mainScript.replace( "nRows = 2", "nRows = 101" ), encoding = "utf-8"   )
        ( workDir / "other.py"  ).write_text( "x = 1.5\n"                                   , encoding = "utf-8-sig" )     # with BOM
        ( workDir / "syntax.py" ).write_text( "def main( :\n"                               , encoding = "utf-8"     )
        demoRun = f'%wsrun "{( workDir / "demo.py" ).as_posix( )}"'

        print( "--- script with main( )" )
        variables, output, exitCode = runSession( workDir, "demo.py", [ ] )
        check( "names"             , sorted( variables ), [ "late", "limit", "matrix", "model", "nRows", "names", "oldModel", "released", "value" ] )
        check( "matrix size, class", ( variables[ "matrix" ][ "size" ], variables[ "matrix" ][ "class" ] ), ( "2×3", "ndarray float64" ) )
        check( "names value"       , variables[ "names" ][ "value" ], "['left', 'right']" )
        check( "model value"       , variables[ "model" ][ "value" ], "<Model>"           )
        check( "output"            , "script started" in output     , True                )
        check( "exit code"         , exitCode                       , 0                   )

        print( "--- run again after editing a module" )
        variables, output, _ = runSession( workDir, "demo.py", [ 'open( "helper.py", "w" ).write( "value = 222\\n" )', "typed = 42", demoRun ] )
        check( "value of the edited module"          , variables[ "value"    ][ "value" ], "222"  )
        check( "typed variable stays"                , variables[ "typed"    ][ "value" ], "42"   )
        check( "objects of the last main( ) released", variables[ "released" ][ "value" ], "True" )

        print( "--- error in main( )" )
        variables, output, _ = runSession( workDir, "error.py", [ ] )
        check( "variables up to the error"    , "matrix" in variables and "late" not in variables, True  )
        check( "traceback shows the error"    , "ValueError: too many rows" in output            , True  )
        check( "traceback without runner code", "runner.py" in output                            , False )

        print( "--- local variables of functions" )
        ( workDir / "func.py"  ).write_text( funcScript                                                        , encoding = "utf-8" )
        ( workDir / "numba.py" ).write_text( "def f( ):\n    a = 1\nif False:\n    import numba\nf( )\n"       , encoding = "utf-8" )
        variables, functions, output = runFuncSession( workDir, "func.py", [ ] )
        check( "functions, in the order of the script" , list( functions )                                      , [ "calcSquare", "useObject", "writeFile", "fail" ] )
        check( "calcSquare: calls and last values"     , functions[ "calcSquare" ]                              , { "calls" : 1000, "vars" : { "square" : "998001", "values" : "[999, 999, 999]", "x" : "999" } } )
        check( "object released at the end of the call", ( variables[ "released" ][ "value" ], functions[ "useObject" ][ "vars" ] ), ( "True", { "model" : "<Model>" } ) )
        check( "file closed at the end of the call"    , variables[ "fileSize" ][ "value" ]                     , "4"                  )
        check( "function with an error"                , functions[ "fail" ]                                    , { "calls" : 1, "vars" : { "before" : "1" } } )
        check( "generator and decorated function work" , variables[ "numbers" ][ "value" ]                      , "[1, 2]"             )
        check( "pickled hook has no effect"            , variables[ "hookCopy" ][ "value" ]                     , "'calcsquare'"       )
        check( "main table without function variables" , "square" in variables                                  , False                )
        check( "error message, no runner code"         , ( "ValueError: wrong value" in output, "runner.py" in output ), ( True, False ) )
        variables, functions, output = runFuncSession( workDir, "func.py", [ "result = calcSquare( 5 )" ] )
        check( "call at the prompt"                    , ( functions[ "calcSquare" ][ "calls" ], functions[ "calcSquare" ][ "vars" ][ "square" ], "fail" in functions ), ( 1001, "25", True ) )
        variables, functions, output = runFuncSession( workDir, "func.py", [ "%reset -f" ] )
        check( "clear workspace: variables, functions" , ( variables, functions )                               , ( { }, { } )         )
        variables, functions, output = runFuncSession( workDir, "func.py", [ f'%wsrun "{( workDir / "other.py" ).as_posix( )}"' ] )
        check( "another script removes the functions"  , functions                                              , { }                  )
        variables, functions, output = runFuncSession( workDir, "numba.py", [ ] )
        check( "script with numba: no hook"            , functions                                              , { }                  )

        print( "--- matrices" )
        ( workDir / "matrix.py" ).write_text( matrixScript, encoding = "utf-8" )
        variables, output, _ = runSession( workDir, "matrix.py", [ ] )
        matrix               = lambda name : variables[ name ].get( "matrix" )
        check( "table of a matrix"                  , matrix( "small"  ), { "rows" : [ 0, 1 ], "cols" : [ 0, 1, 2 ], "cells" : [ [ "0.50", "-1.25", "0.00" ], [ "0.00", "3.00", "2.00e-09" ] ] } )
        check( "large numbers: with exponent"       , matrix( "large"  )[ "cells" ][ 0 ]               , [ "2.5e+09", "0.0e+00" ]   )
        check( "integers"                           , matrix( "ints"   )[ "cells" ]                    , [ [ "1", "-20" ] ]         )
        check( "20×20: complete"                    , ( len( matrix( "m20" )[ "rows" ] ), len( matrix( "m20" )[ "cells" ][ 19 ] ) ), ( 20, 20 ) )
        check( "1000×3: first and last rows"        , [ matrix( "long" )[ "rows" ][ i ] for i in ( 0, 99, 100, 199 ) ], [ 0, 99, 900, 999 ] )
        check( "100×100: shown rows and columns"    , ( len( matrix( "m100" )[ "rows" ] ), len( matrix( "m100" )[ "cols" ] ) ), ( 50, 40 ) )
        check( "vector, 3 axes, empty: no table"    , [ matrix( name ) for name in ( "vector", "cube", "empty" ) ], [ None ] * 3    )
        check( "vector with 400 elements: complete" , variables[ "vector" ][ "detail" ].endswith( "]" ), True                       )

        print( "--- other cases" )
        variables, output, _ = runSession( workDir, "demo.py", [ f'%wsrun "{( workDir / "other.py" ).as_posix( )}"' ] )
        check( "another script removes the variables of main( )", ( "matrix" in variables, variables[ "x" ][ "value" ] ), ( False, "1.5" ) )
        variables, output, _ = runSession( workDir, "demo.py", [ "%reset -f" ] )
        check( "clear workspace", variables, { } )
        ( workDir / "otherEnv" / "Lib" / "site-packages" ).mkdir( parents = True )
        os.environ[ "VIRTUAL_ENV" ] = str( workDir / "otherEnv" )
        variables, output, _        = runSession( workDir, "other.py", [ "import sys", "foreign = [ p for p in sys.path if 'otherEnv' in p ]" ] )
        del os.environ[ "VIRTUAL_ENV" ]
        check( "packages of another virtual environment are ignored", variables[ "foreign" ][ "value" ], "[]" )
        variables, output, exitCode = runSession( workDir, "syntax.py", [ "y = 2" ] )
        check( "syntax error is reported, prompt stays open", ( "SyntaxError" in output, sorted( variables ), exitCode ), ( True, [ "y" ], 0 ) )

    print( "\nall checks passed" if all( results ) else f"\n{results.count( False )} check(s) FAILED" )
    sys.exit( 0 if all( results ) else 1 )


if __name__ == "__main__":
    main( )
