"""Build the VSIX package of the extension without Node.js (no vsce needed).

Run:      python build_vsix.py
Install:  code --install-extension python-script-variable-explorer-<version>.vsix
"""
import json
import zipfile
from   pathlib           import Path
from   xml.sax.saxutils  import escape

extDir   = Path( __file__ ).resolve( ).parent
extFiles = [ "package.json"      ,                                  # files of the extension, relative to extDir
             "extension.js"      ,
             "README.md"         ,
             "CHANGELOG.md"      ,
             "LICENSE"           ,
             "docs/table.png"    ,
             "python/runner.py"  ,
             "media/icon.svg"    ,
             "media/icons.woff"  ]

contentTypesXml = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json"         ContentType="application/json"/>
  <Default Extension=".js"           ContentType="application/javascript"/>
  <Default Extension=".md"           ContentType="text/markdown"/>
  <Default Extension=".png"          ContentType="image/png"/>
  <Default Extension=".py"           ContentType="text/plain"/>
  <Default Extension=".svg"          ContentType="image/svg+xml"/>
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
  <Default Extension=".woff"         ContentType="font/woff"/>
  <Override PartName="/extension/LICENSE" ContentType="text/plain"/>
</Types>
"""

manifestTemplate = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{displayName}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>{tags}</Tags>
    <Categories>{categories}</Categories>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}"/>
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def main( ) -> None :
    """Write <name>-<version>.vsix next to this file."""
    pkg      = json.loads( ( extDir / "package.json" ).read_text( encoding = "utf-8" ) )
    manifest = manifestTemplate.format( name        = escape( pkg[ "name"        ] )            ,
                                        version     = escape( pkg[ "version"     ] )            ,
                                        publisher   = escape( pkg[ "publisher"   ] )            ,
                                        displayName = escape( pkg[ "displayName" ] )            ,
                                        description = escape( pkg[ "description" ] )            ,
                                        tags        = escape( ",".join( pkg[ "keywords"   ] ) ) ,
                                        categories  = escape( ",".join( pkg[ "categories" ] ) ) ,
                                        engine      = escape( pkg[ "engines"     ][ "vscode" ] ) )
    vsixPath = extDir / f"{pkg[ 'name' ]}-{pkg[ 'version' ]}.vsix"
    with zipfile.ZipFile( vsixPath, "w", zipfile.ZIP_DEFLATED ) as vsix:
        vsix.writestr( "[Content_Types].xml"   , contentTypesXml )
        vsix.writestr( "extension.vsixmanifest", manifest        )
        for relPath in extFiles:
            vsix.write( extDir / relPath, "extension/" + relPath )
    print( f"written: {vsixPath}" )
    return


if __name__ == "__main__":
    main( )
