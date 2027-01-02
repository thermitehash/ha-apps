"""Practice card: the clock's ten braille digits, same dots, under large raised numerals.
Needs build123d: python3 practice_card.py OUT.stl"""
import sys
from build123d import *
DOT = {1:'1',2:'12',3:'14',4:'145',5:'15',6:'124',7:'1245',8:'125',9:'24',0:'245'}
POS = {'1':(-1,1),'2':(-1,-1),'4':(1,1),'5':(1,-1)}
W, H, T = 190, 110, 2.4
with BuildPart() as card:
    with BuildSketch():
        RectangleRounded(W, H, 5)
        # Cut corner: top right, so the card can be turned the right way up by feel.
        with Locations((W/2, H/2)): Rectangle(24, 24, rotation=45, mode=Mode.SUBTRACT)
    extrude(amount=T)
    for i, d in enumerate([1,2,3,4,5,6,7,8,9,0]):
        x = (i % 5 - 2) * 36; y = 26 if i < 5 else -26
        with BuildSketch(Plane.XY.offset(T)):
            with Locations((x, y + 7)): Text(str(d), 30, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.8)
        for q in DOT[d]:
            px, py = POS[q]
            with BuildSketch(Plane.XY.offset(T)):
                with Locations((x + px*1.75, y - 17 + py*1.75)): Circle(1.2)
            dot = extrude(amount=1.2, taper=15)
            fillet(dot.edges().group_by(Axis.Z)[-1], 0.5)
print(card.part.bounding_box().size, len(card.part.solids()), card.part.is_valid, card.part.volume/1000*1.24, 'g')
export_stl(card.part, sys.argv[1], tolerance=0.03, angular_tolerance=0.3)
