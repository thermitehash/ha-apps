import math, sys, pathlib
P=pathlib.Path(sys.argv[1])
def w(n,s): (P/(n+'.txt')).write_text(s.lstrip('\n'))
DOT={1:'1',2:'12',3:'14',4:'145',5:'15',6:'124',7:'1245',8:'125',9:'24',0:'245'}
POS={'1':(-1,1),'2':(-1,-1),'4':(1,1),'5':(1,-1)}
NAMES={'hours':[str(h) for h in range(1,13)],'tens':list('012345')+['-'],'ones':list('0123456789')+['-']}
TITLE={'hours':'Hours wheel','tens':'Tens of minutes wheel','ones':'Minutes wheel'}
def wheel(k):
    f=NAMES[k]; cells=[8,17] if k=='hours' else [10,10]; nx=25.8 if k=='hours' else 20
    s=f'''
partdown 3
part "{TITLE[k]}" {{
  material "PLA"
  color "#ffffff"
  made by print(walls: 3, infill: 15, layer: 0.12 mm, supports: true, multicolor: true, piece: "{k}")
  or made by print(process: "SLS"), material "PA12"

  param across = 68 mm in 68..68 mm "Wheel size across flats"
  param wide = 33 mm in 33..33 mm "Wheel width"
  param gap = 3.5 mm in 2.4..3.6 mm "Braille dot spacing"
  param dot_d = 2.4 mm in 1.6..2.4 mm "Braille dot width"
  param dot_h = 1.2 mm in 0.6..1.2 mm "Braille dot height"
  // rough: reach of an MG90S with its horn fitted; measure yours and change this if the wheel sits off centre
  param horn_reach = 14.1 mm in 12..17 mm "Open side to horn face"

  // The rim has 24 flats, 15 degrees apart. Twelve fit in the servo's travel.
  sketch rim_plan on yz {{
    rim = ngon(24, across: across, turn: 7.5 deg)
  }}
  rim = extrude(rim_plan, wide)
  // Open on the servo side, so the servo sits inside the wheel.
  sketch servo_side on yz(horn_reach) {{ hollow = circle(d: 61 mm) }}
  servo_room = cut(servo_side, depth: horn_reach)
  // Open on the other side, for the next servo and a screwdriver.
  sketch far_side on yz(wide) {{ hollow = circle(d: 61 mm) }}
  far_room = cut(far_side, depth: wide - horn_reach - 3 mm)
  // The double-arm horn drops into this slot.
  sketch horn_plan on yz(horn_reach) {{ arms = slot(from: [-14 mm, 0], to: [14 mm, 0], width: 7 mm) }}
  horn_slot = cut(horn_plan, depth: -1 * 1 mm)
'''
    s=s.replace("horn_slot = cut(horn_plan, depth: -1 * 1 mm)","horn_slot = cut(horn_deep, depth: 1.5 mm)").replace("sketch horn_plan on yz(horn_reach)","sketch horn_deep on yz(horn_reach + 1.5 mm)")
    s+='''  // Centre screw, and a choice of small holes for the horn's own screws.
  sketch screw_plan on yz {
    centre = circle(d: 6 mm)
    arm_holes = repeat(circle(d: 1.4 mm), at: [[-13 mm, 0], [-11 mm, 0], [-9 mm, 0], [9 mm, 0], [11 mm, 0], [13 mm, 0]])
  }
  screws = cut(screw_plan)
'''
    for i,t in enumerate(f):
        a=math.radians(-15*i); c,sn=math.cos(a),math.sin(a)
        s+=f'  // Flat for "{t}".\n  frame flat_{i} = place(origin: [0, {34*c:.5f} mm, {34*sn:.5f} mm], z: [0, {c:.7f}, {sn:.7f}], x: [1, 0, 0])\n'
        if t=='-':
            s+=f'  sketch dots_plan_{i} on flat_{i} {{ bar = slot(from: [{cells[0]-2.5} mm, 0], to: [{cells[0]+2.5} mm, 0], width: 1.8 mm) }}\n  dots_{i} = extrude(dots_plan_{i}, dot_h, from: 0)\n'
            s=s.replace(', dot_h, from: 0)',', dot_h)')
        else:
            pts=[]
            cs=cells if len(t)==2 else cells[1:]
            for d,cx in zip(t,cs):
                for q in DOT[int(d)]:
                    x,y=POS[q]; pts.append(f'[{cx} mm {"+" if x>0 else "-"} gap / 2, {"" if y>0 else "-"}gap / 2]')
            s+=f'  sketch dots_plan_{i} on flat_{i} {{ dots = repeat(circle(d: dot_d), at: [{", ".join(pts)}]) }}\n  dots_{i} = extrude(dots_plan_{i}, dot_h, draft: 15 deg)\n  round_{i} = fillet(edges(dots_{i}.end), 0.6 mm)\n'
            s+=f'  sketch ink_plan_{i} on flat_{i} {{ ink = text("{t}", height: 7.5 mm, font: bold, at: [{nx} mm, -3.75 mm], align: center) }}\n  ink_{i} = cut(ink_plan_{i}, depth: 0.6 mm)\n'
    s+='  frame axle = place(origin: [0, 0, 0], z: [1, 0, 0], x: [0, 1, 0])\n  frame print_bed = place(origin: [0, 0, 0], z: [-1, 0, 0], x: [0, 1, 0])\n}\n'
    w(k+'.part',s)
    s=f'''
partdown 3
part "{TITLE[k]} numerals" {{
  material "PLA"
  color "#111111"
  made by print(walls: 2, infill: 100, layer: 0.12 mm, supports: true, multicolor: true, piece: "{k}")
'''
    for i,t in enumerate(f):
        if t=='-': continue
        a=math.radians(-15*i); c,sn=math.cos(a),math.sin(a)
        s+=f'  // "{t}", flush with its flat so a finger feels only the dots.\n  frame flat_{i} = place(origin: [0, {34*c:.5f} mm, {34*sn:.5f} mm], z: [0, {c:.7f}, {sn:.7f}], x: [1, 0, 0])\n  sketch ink_plan_{i} on flat_{i} {{ ink = text("{t}", height: 7.5 mm, font: bold, at: [{nx} mm, -3.75 mm], align: center) }}\n  ink_{i} = extrude(ink_plan_{i}, 0.6 mm, down: true)\n'
    s+='  frame axle = place(origin: [0, 0, 0], z: [1, 0, 0], x: [0, 1, 0])\n}\n'
    w(k+'_numerals.part',s)
for k in NAMES: wheel(k)
n=(-math.sin(math.radians(50)),math.cos(math.radians(50)))
CZ=44; F=36.5
def on(d,t,): # plane point at distance d, t up slope, (y,z)
    return n[0]*d+n[1]*t, CZ+n[1]*d-n[0]*t
def plane_at_y(d,y): return CZ+(d-n[0]*y)/n[1]
def plane_at_z(d,z): return (d-n[1]*(z-CZ))/n[0]
def poly(d,yf,yb,zb,zt):
    return ', '.join(f'[{a:.3f} mm, {b:.3f} mm]' for a,b in [(yf,zb),(yb,zb),(yb,zt),(plane_at_z(d,zt),zt),(yf,plane_at_y(d,yf))])
oy,oz=on(F,0)
win=[(3.5,31.5),(45,65),(85,105)]
rects=' + '.join(f'rect({b-a} mm, 10.8 mm, center: [{(a+b)/2} mm, 0], corner: 2 mm)' for a,b in win)
s=f'''
partdown 3
part "Shell" {{
  material "PLA"
  color "#4f7f78"
  made by print(walls: 3, infill: 15)
  or made by print(process: "SLS"), material "PA12"

  // Side profile: upright front, a face that leans back, a flat top.
  sketch profile on yz(-27.5 mm) {{ side = polygon([{poly(F,-39.2,60.5,0,83.2)}], corner: [3 mm, 5 mm, 5 mm, 6 mm, 6 mm]) }}
  body = extrude(profile, 145 mm)
  // Soft ends, so a hand in the dark meets no sharp corner.
  soft_ends = fillet(edges(body.start, body.sides) + edges(body.end, body.sides), 2 mm)
  // The room inside, open underneath.
  sketch room_plan on yz(115 mm) {{ room = polygon([{poly(F-2.5,-36.7,58,-5,80.7)}]) }}
  room = cut(room_plan, depth: 140 mm)
'''
for i,(a,b) in enumerate(win):
    x0=40*i
    s+=f'''  // Room for wheel {i+1} to turn close behind the face.
  sketch wheel_room_plan_{i} on yz({x0+34.2} mm) {{ turn_room = circle(r: 35 mm, center: [0, 44 mm]) }}
  wheel_room_{i} = cut(wheel_room_plan_{i}, depth: 35.4 mm)
  // Extra room where the raised dots pass.
  sketch dot_room_plan_{i} on yz({b+.5} mm) {{ dot_room = circle(r: 36.2 mm, center: [0, 44 mm]) }}
  dot_room_{i} = cut(dot_room_plan_{i}, depth: {b-a+1} mm)
'''
s+=f'''  // The face, seen straight on: x to the right, y up the slope.
  frame face = place(origin: [0, {oy:.5f} mm, {oz:.5f} mm], z: [0, {n[0]:.7f}, {n[1]:.7f}], x: [1, 0, 0])
  // Three windows: hours, tens of minutes, minutes.
  sketch windows_plan on face {{ windows = {rects} }}
  windows = cut(windows_plan, depth: 9 mm)
  // A raised bar between hours and minutes, where a clock has its colon.
  sketch colon_plan on face {{ colon = slot(from: [38.25 mm, -5 mm], to: [38.25 mm, 5 mm], width: 2 mm) }}
  colon = extrude(colon_plan, 1.2 mm)
  soft_colon = fillet(edges(colon.end), 0.6 mm)
  // A shallow bed for the copper tape that senses a hand.
  sketch tape_plan on face {{ tape = rect(122 mm, 6.5 mm, center: [45 mm, -11.5 mm]) }}
  tape_bed = cut(tape_plan, depth: 0.2 mm)
  // The tape's end tucks inside here.
  sketch slit_plan on face {{ slit = rect(1.6 mm, 7 mm, center: [-16 mm, -11.5 mm]) }}
  tape_slit = cut(slit_plan, depth: 8 mm)
  // Cable opening at the back, open at the bottom.
  sketch cable_plan on xz {{ cable = rect(14 mm, 20 mm, center: [4.2 mm, 4.5 mm], corner: 2 mm) }}
  cable_notch = extrude(cable_plan, 1 mm)
'''
s=s.replace("sketch cable_plan on xz {","sketch cable_plan on xz(-62 mm) {").replace("cable_notch = extrude(cable_plan, 1 mm)","cable_notch = cut(cable_plan, depth: -4 mm)")
s=s.replace("sketch cable_plan on xz(-62 mm)","sketch cable_plan on xz(-56 mm)").replace("cut(cable_plan, depth: -4 mm)","cut(cable_plan, depth: 8 mm)")
for i,(x,nm) in enumerate([(-15,'left'),(115,'right')]):
    s+=f'''  // Screw blocks, {nm} side, tapered so they print without supports.
  sketch front_block_plan_{i} on yz({x} mm) {{ block = polygon([[-37.5 mm, 3.3 mm], [-27 mm, 3.3 mm], [-27 mm, 8 mm], [-37.5 mm, 18.5 mm]]) }}
  front_block_{i} = extrude(front_block_plan_{i}, 10.5 mm, down: true)
  sketch back_block_plan_{i} on yz({x} mm) {{ block = polygon([[58.5 mm, 3.3 mm], [48 mm, 3.3 mm], [48 mm, 8 mm], [58.5 mm, 18.5 mm]]) }}
  back_block_{i} = extrude(back_block_plan_{i}, 10.5 mm, down: true)
'''
s+='''  // Pilot holes for M3 screws that come up through the base.
  sketch pilot_plan on xy(3.3 mm) { pilots = repeat(circle(d: 2.6 mm), at: [[-20 mm, -32 mm], [110 mm, -32 mm], [-20 mm, 53 mm], [110 mm, 53 mm]]) }
  pilots = cut(pilot_plan, from: 0, depth: 1 mm)
  frame print_bed = place(body.top, at: [0, 0])
  frame seat = place(origin: [0, 0, 0], z: [0, 0, 1])
}
'''
s=s.replace("sketch pilot_plan on xy(3.3 mm)","sketch pilot_plan on xy(11.3 mm)").replace("cut(pilot_plan, from: 0, depth: 1 mm)","cut(pilot_plan, depth: 8.5 mm)")
w('shell.part',s)
posts=[0,40,80]
foot=[(x+dx,dy) for x in posts for dx in (-10.5,7.5) for dy in (-9,9)]
fl=', '.join(f'[{a} mm, {b} mm]' for a,b in foot)
w('base.part',f'''
partdown 3
part "Base" {{
  material "PLA"
  color "#4f7f78"
  made by print(walls: 3, infill: 20)
  or made by print(process: "SLS"), material "PA12"

  sketch plate_plan on xy {{ plate = rect(139.4 mm, 94 mm, center: [45 mm, 10.65 mm], corner: 1 mm) }}
  plate = extrude(plate_plan, 3 mm)
  // M3 countersunk screws, two or four to each servo post.
  post_screws = hole(plate.bottom, at: mirrored_list, d: 3.4 mm, countersink_d: 6.4 mm)
  shell_screws = hole(plate.bottom, at: [[-20 mm, 32 mm], [110 mm, 32 mm], [-20 mm, -53 mm], [110 mm, -53 mm]], d: 3.4 mm, countersink_d: 6.4 mm)
  // Posts for the servo driver board, 55.9 by 19 mm apart.
  sketch standoff_plan on plate.top {{ posts = repeat(circle(d: 5.5 mm), at: grid(center: [66 mm, 44 mm], count: [2, 2], step: [55.9 mm, 19 mm])) }}
  standoffs = extrude(standoff_plan, 4 mm)
  board_pilots = hole(standoffs.end, at: grid(center: [66 mm, 44 mm], count: [2, 2], step: [55.9 mm, 19 mm]), d: 2.1 mm, depth: 5.5 mm)
  // A snug tray for the AtomS3 Lite, upside down with its USB port to the back.
  sketch tray_plan on plate.top {{
    outer = rect(28 mm, 26.5 mm, center: [4.2 mm, 43.9 mm], corner: 1.5 mm)
    inner = rect(24.5 mm, 24.5 mm, center: [4.2 mm, 45.3 mm])
    gap = rect(14 mm, 40 mm, center: [4.2 mm, 50 mm])
    tray = outer - inner - gap
  }}
  tray = extrude(tray_plan, 7 mm)
  frame seat = place(origin: [0, 0, 0], z: [0, 0, 1])
  frame top = place(origin: [0, 0, 3 mm], z: [0, 0, 1])
  frame posts = place(origin: [0, 0, 3 mm], z: [0, 0, 1])
  frame post_1 = place(origin: [0, 0, 3 mm], z: [0, 0, 1])
  frame post_2 = place(origin: [40 mm, 0, 3 mm], z: [0, 0, 1])
  frame post_3 = place(origin: [80 mm, 0, 3 mm], z: [0, 0, 1])
  frame board = place(origin: [66 mm, 44 mm, 7 mm], z: [0, 0, 1])
  frame atom = place(origin: [4.2 mm, 45.3 mm, 3 mm], z: [0, 0, 1])
  frame print_bed = place(plate.bottom, at: [0, 0])
}}
'''.replace('mirrored_list','['+', '.join(f'[{a} mm, {-b} mm]' for a,b in foot)+']').replace('  frame posts = place(origin: [0, 0, 3 mm], z: [0, 0, 1])\n',''))
w('post.part','''
partdown 3
part "Servo post" {
  material "PLA"
  color "#d9a441"
  made by print(walls: 4, infill: 30)
  or made by print(process: "SLS"), material "PA12"

  param shaft_z = 41 mm in 41..41 mm "Shaft height above the base"
  param servo_l = 23.3 mm in 22.5..24 mm "Servo opening, long"
  param servo_w = 12.7 mm in 12..13.2 mm "Servo opening, wide"

  // Upright plate. The servo's ears screw to its wheel side.
  sketch plate_plan on yz(-5.5 mm) { plate = polygon([[-16 mm, 0], [16 mm, 0], [12 mm, shaft_z + 13 mm], [-12 mm, shaft_z + 13 mm]], corner: [0, 0, 4 mm, 4 mm]) }
  plate = extrude(plate_plan, 4 mm)
  // Low foot that fits under the wheels on both sides.
  sketch foot_plan on xy { foot = rect(28 mm, 30 mm, center: [-1.5 mm, 0], corner: 2 mm) }
  foot = extrude(foot_plan, 4 mm)
  // The servo body passes through, long end down. Its shaft is 5.9 mm from the top end.
  sketch servo_plan on yz { servo = rect(servo_w, servo_l, center: [0, shaft_z - 5.5 mm]) }
  servo_hole = cut(servo_plan)
  // Pilot holes for the servo's own ear screws, 28 mm apart.
  sketch ear_plan on yz { ears = repeat(circle(d: 1.6 mm), at: [[0, shaft_z + 8.5 mm], [0, shaft_z - 19.5 mm]]) }
  ear_holes = cut(ear_plan)
  // Pilot holes for M3 screws from below.
  foot_pilots = hole(foot.bottom, at: [[-10.5 mm, 9 mm], [7.5 mm, 9 mm], [-10.5 mm, -9 mm], [7.5 mm, -9 mm]], d: 2.6 mm)
  frame seat = place(origin: [0, 0, 0], z: [0, 0, 1])
  frame shaft = place(origin: [0, 0, shaft_z], z: [1, 0, 0], x: [0, 1, 0])
  frame ears = place(origin: [-1.5 mm, 0, shaft_z], z: [1, 0, 0], x: [0, 0, 1])
  frame print_bed = place(foot.bottom, at: [0, 0])
}
''')
w('servo.part','''
partdown 3
part "MG90S servo" {
  // rough: outline of a common MG90S; makers differ by up to a millimetre
  mass 13.5 g
  color "#3b6ea8"
  bought
  sketch body_plan on xy(-18.5 mm) { body = rect(22.8 mm, 12.2 mm, center: [-5.5 mm, 0], corner: 0.5 mm) }
  body = extrude(body_plan, 25 mm)
  sketch ears_plan on xy { ears = rect(32.5 mm, 12.2 mm, center: [-5.5 mm, 0], corner: 1 mm) - circle(d: 2 mm, center: [8.5 mm, 0]) - circle(d: 2 mm, center: [-19.5 mm, 0]) }
  ears = extrude(ears_plan, 2.5 mm)
  sketch boss_plan on xy(6.5 mm) { boss = circle(d: 11.8 mm) + circle(d: 5 mm, center: [-6 mm, 0]) }
  boss = extrude(boss_plan, 4 mm)
  color boss.sides "#3b6ea8"
  frame mount = place(origin: [0, 0, 0], z: [0, 0, 1], x: [1, 0, 0])
}
''')
w('horn.part','''
partdown 3
part "Servo horn" {
  // rough: typical double-arm horn from the servo's bag
  mass 0.5 g
  color "#fafafa"
  bought
  sketch hub_plan on yz(11 mm) { hub = circle(d: 6.9 mm) }
  hub = extrude(hub_plan, 4.5 mm)
  sketch arms_plan on yz(14.1 mm) { arms = slot(from: [-14 mm, 0], to: [14 mm, 0], width: 6 mm, end_width: 6 mm) }
  arms = extrude(arms_plan, 1.4 mm)
  frame axle = place(origin: [0, 0, 0], z: [1, 0, 0], x: [0, 1, 0])
}
''')
w('driver.part','''
partdown 3
part "PCA9685 servo driver" {
  // rough: common 62.5 by 25.4 mm board sold with its pins already soldered
  mass 12 g
  color "#2456a6"
  bought
  sketch board_plan on xy { board = rect(62.5 mm, 25.4 mm, corner: 2 mm) - repeat(circle(d: 2.9 mm), at: grid(center: [0, 0], count: [2, 2], step: [55.9 mm, 19 mm])) }
  board = extrude(board_plan, 1.6 mm)
  sketch rows_plan on board.top { rows = repeat(rect(10 mm, 7.6 mm), at: row(from: [-18.5 mm, 8.5 mm], to: [18.5 mm, 8.5 mm], count: 4)) }
  rows = extrude(rows_plan, 8.5 mm)
  color rows.sides "#2f2f33"
  frame seat = place(origin: [0, 0, 0], z: [0, 0, 1])
}
''')
w('atom.part','''
partdown 3
part "AtomS3 Lite" {
  mass 8 g
  color "#e8e6e1"
  bought
  sketch case_plan on xy { case = rect(24 mm, 24 mm, corner: 3 mm) }
  case = extrude(case_plan, 9.5 mm)
  sketch port_plan on case.back { port = slot(from: [-2.9 mm, 5.8 mm], to: [2.9 mm, 5.8 mm], width: 3.2 mm) }
  port = cut(port_plan, depth: 6 mm)
  frame seat = place(origin: [0, 0, 0], z: [0, 0, 1])
}
''')
a='''
partdown 3
assembly "Braille touch clock" {
  use base = part("base.part")
  use shell = part("shell.part")
  use post = part("post.part", copies: 3)
  use servo = part("servo.part", copies: 3)
  use horn = part("horn.part", copies: 3)
  use driver = part("driver.part")
  use atom = part("atom.part")
'''
for k in NAMES: a+=f'  use {k} = part("{k}.part")\n  use {k}_ink = part("{k}_numerals.part")\n'
a+='''  joint shell_on = fixed(base.seat, shell.seat, same_way: true)
  joint board_on = fixed(base.board, driver.seat, same_way: true)
  joint atom_in = fixed(base.atom, atom.seat, same_way: true)
'''
show={'hours':9,'tens':0,'ones':8}; lim={'hours':11,'tens':6,'ones':10}
for i,k in enumerate(NAMES):
    a+=f'''  joint post_{i+1} = fixed(base.post_{i+1}, post[{i}].seat, same_way: true)
  joint servo_{i+1} = fixed(post[{i}].ears, servo[{i}].mount, same_way: true)
  joint {k}_turn = revolute(post[{i}].shaft, {k}.axle, limit: 140..{140+15*lim[k]} deg, at: {140+15*show[k]} deg, same_way: true)
  joint {k}_ink_in = fixed({k}.axle, {k}_ink.axle, same_way: true)
  joint horn_{i+1} = fixed({k}.axle, horn[{i}].axle, same_way: true)
'''
a+='  pose no_time = [hours_turn: 275 deg, tens_turn: 230 deg, ones_turn: 290 deg]\n}\n'
w('main.asm',a)
