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
