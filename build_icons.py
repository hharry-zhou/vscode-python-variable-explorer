"""Builds media/icons.woff: the run button and the arrow of its menu.

VS Code leaves a fixed space between two buttons and reserves its split button (as used by the
Python extension) for itself. Here the circle is therefore drawn slightly to the right and the arrow
at the left edge of its field, so that both look like one button. As a font, the icons take the
colours of the theme.

Run:  python build_icons.py      (needs fontTools; only after changing an icon)
"""
import math
from   pathlib                 import Path
from   fontTools.fontBuilder   import FontBuilder
from   fontTools.pens.ttGlyphPen import TTGlyphPen

fontPath = Path( __file__ ).resolve( ).parent / "media" / "icons.woff"
unit     = 100                                              # font units per pixel; an icon field has 16 x 16 pixels
runShift = 2.5                                              # [px] circle: to the right of the centre of its field
arrowX   = 1.5                                              # [px] centre of the arrow; centre of the field: 8


def drawPolygon( pen_    : TTGlyphPen                    ,
                 points_ : list[ tuple[ float, float ] ] ) -> None :
    """Closed polygon; points in pixels, origin at the lower left corner of the icon field."""
    points = [ ( round( x * unit ), round( y * unit ) ) for x, y in points_ ]
    pen_.moveTo( points[ 0 ] )
    for point in points[ 1 : ]:
        pen_.lineTo( point )
    pen_.closePath( )
    return


def getCirclePoints( x_         : float ,
                     y_         : float ,
                     radius_    : float ,
                     direction_ : int   ) -> list[ tuple[ float, float ] ] :
    """Circle as a polygon; direction -1: filled, +1: hole."""
    nPoints = 72
    angles  = [ direction_ * 2 * math.pi * i / nPoints for i in range( nPoints ) ]
    return [ ( x_ + radius_ * math.cos( a ), y_ + radius_ * math.sin( a ) ) for a in angles ]


def createRunGlyph( ) -> object :
    """Circle with a play symbol."""
    pen = TTGlyphPen( None )
    x   = 8 + runShift
    drawPolygon( pen, getCirclePoints( x, 8, 7.0, -1 ) )
    drawPolygon( pen, getCirclePoints( x, 8, 6.0, +1 ) )
    drawPolygon( pen, [ ( x - 1.9, 10.9 ), ( x + 2.9, 8.0 ), ( x - 1.9, 5.1 ) ] )
    return pen.glyph( )


def createArrowGlyph( ) -> object :
    """Small arrow pointing down, size and line width as in the split button of VS Code."""
    pen   = TTGlyphPen( None )
    width = 3.85                                            # [px] half width of the arrow
    d     = 0.4 * math.sqrt( 2 )                            # [px] line width 0.8 px at 45 degrees
    top   = 8.3 + 0.5 * width
    tip   = 8.3 - 0.5 * width
    drawPolygon( pen, [ ( arrowX - width    , top     ) ,
                        ( arrowX - width + d, top + d ) ,
                        ( arrowX            , tip + d ) ,
                        ( arrowX + width - d, top + d ) ,
                        ( arrowX + width    , top     ) ,
                        ( arrowX            , tip - d ) ] )
    return pen.glyph( )


def main( ) -> None :
    """Write the font."""
    em      = 16 * unit
    glyphs  = { ".notdef" : TTGlyphPen( None ).glyph( ), "run" : createRunGlyph( ), "arrow" : createArrowGlyph( ) }
    builder = FontBuilder( em, isTTF = True )
    builder.setupGlyphOrder      ( list( glyphs ) )
    builder.setupCharacterMap    ( { 0xE001 : "run", 0xE002 : "arrow" } )
    builder.setupGlyf            ( glyphs )
    builder.setupHorizontalMetrics( { name : ( em, getattr( builder.font[ "glyf" ][ name ], "xMin", 0 ) ) for name in glyphs } )
    builder.setupHorizontalHeader( ascent = em, descent = 0 )
    builder.setupNameTable       ( { "familyName" : "workspace-panel-icons", "styleName" : "Regular" } )
    builder.setupOS2             ( sTypoAscender = em, sTypoDescender = 0, sTypoLineGap = 0, usWinAscent = em, usWinDescent = 0 )
    builder.setupPost            ( )
    font                     = builder.font
    font.recalcTimestamp     = False                        # same input, same file
    font[ "head" ].created   = 0
    font[ "head" ].modified  = 0
    font.flavor              = "woff"
    font.save( fontPath )
    print( f"written: {fontPath}" )
    return


if __name__ == "__main__":
    main( )
