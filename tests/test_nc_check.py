from mastercam_mcp.nc_check import check_nc

GOOD = """%
O1234(PART)
G20
G0 G17 G40 G49 G80 G90
T1 M6
G0 G90 G54 X-1. Y0. S3000 M3
G43 H1 Z1. M8
Z.1
G1 Z-.25 F10.
X2. F30.
G3 X3. Y1. I0. J1.
G0 Z1.
G98 G81 X1. Y1. Z-.5 R.1 F8.
X2.
G80
M5
G91 G28 Z0.
M30
%
"""


def test_clean_program():
    r = check_nc(GOOD, travel_limits={"x": [-5, 5], "y": [-5, 5], "z": [-2, 2]}, stock_top_z=0)
    assert r["ok"] and r["errors"] == 0 and r["warnings"] == 0, r["issues"]
    assert r["program_number"] == "1234"
    t1 = r["tools"][0]
    assert t1["tool"] == 1 and t1["h"] == [1] and t1["min_z"] == -0.5 and 30.0 in t1["feeds"] and t1["rpm"] == [3000.0]
    assert r["extents"]["max"][1] == 1.0 and r["extents"]["max"][0] == 3.0


def test_arc_bulge_counts_for_travel():
    # CCW from (0,0) to (2,0) about (1,0) runs through 270 degrees: the arc dips to Y-1 although both ends are at Y0.
    prog = "T1 M6\nS1000 M3\nG43 H1 Z1.\nG0 X0. Y0.\nG1 Z0. F5.\nG3 X2. Y0. I1. J0.\nM30\n"
    r = check_nc(prog, travel_limits={"y": [-0.5, 5]})
    assert any("Y-1.0000" in i["message"] for i in r["issues"]), r["issues"]


def test_faults_are_flagged():
    cases = {
        "G1 move with F0": GOOD.replace("X2. F30.", "X2. F0."),
        "spindle off": GOOD.replace("S3000 M3", "S3000"),
        "length offset H7": GOOD.replace("G43 H1", "G43 H7"),
        "Rapid move in XY below the stock top": GOOD.replace("G0 Z1.\nG98", "G0 Z-.1\nX0.\nG98"),
        "No program end": GOOD.replace("M30", ""),
        "Canned cycle with F0": GOOD.replace("R.1 F8.", "R.1 F0."),
        "outside the travel": GOOD.replace("X2. F30.", "X12. F30."),
        "above its R plane": GOOD.replace("Z-.5 R.1", "Z.5 R.1"),
    }
    for text, prog in cases.items():
        r = check_nc(prog, travel_limits={"x": [-5, 5]}, stock_top_z=0)
        assert any(text in i["message"] for i in r["issues"]), (text, r["issues"])


def test_rigid_tap_m29_runs_the_spindle():
    # Rigid tapping: M29 S.. starts the synchronized spindle for the G84 that follows; there is no M3.
    prog = "T3 M6\nG0 G90 G54 X1. Y1.\nG43 H3 Z1.\nG95\nM29 S500\nG98 G84 Z-.5 R.1 F.05\nG80\nG94\nM5\nM30\n"
    r = check_nc(prog)
    assert not any("spindle off" in i["message"] for i in r["issues"]), r["issues"]
