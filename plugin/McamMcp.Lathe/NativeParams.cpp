// Operation parameters: the values every lathe operation takes from the caller, and each type's own. Compiled
// without /clr.
#include "pch.h"
#include "Native.h"
#include "NativeInternal.h"
#include "AssocHok_CH.h"
#include <cmath>

namespace mcl
{
    // op_tool_info.coolant bits (Mastercam's legacy coolant word).
    static const short kCoolantBits[] = { 0, 0x0008, 0x0010, 0x0020, 0x0040 };

    void ApplyCommon(operation& op, const OpCommon& c)
    {
        auto& tl = op.tl;
        if (c.css > 0) { tl.use_css = true; tl.rpm = (long)std::lround(c.css); }
        else if (c.rpm > 0) { tl.use_css = false; tl.rpm = (long)std::lround(c.rpm); }
        if (c.maxRpm > 0) tl.max_ss = (long)std::lround(c.maxRpm);
        if (c.feedPerRev > 0) tl.feed = -c.feedPerRev;   // negative = per revolution
        if (c.coolant > 0 && c.coolant < (int)(sizeof(kCoolantBits) / sizeof(kCoolantBits[0]))) tl.coolant = kCoolantBits[c.coolant];
        if (!c.name.empty()) _tcsncpy_s(op.comment, c.name.c_str(), _TRUNCATE);
    }

    static operation& LiveOp(int opId)
    {
        operation* op = FindOp(opId);
        if (!op) throw LatheError{ L"NotFound", L"No operation " + std::to_wstring(opId) };
        return *op;
    }

    static void Save(int opId)
    {
        if (!OpManager(&LiveOp(opId), OPMGR_REWRITE) || !OpManager(&LiveOp(opId), OPMGR_NCI_FLAG))
            throw LatheError{ L"SdkError", L"Mastercam did not save operation " + std::to_wstring(opId) };
    }

    void SetFaceParams(int opId, const FaceParams& p)
    {
        operation& op = LiveOp(opId);
        if (op.opcode != TP_LFACE) throw LatheError{ L"SdkError", L"Operation " + std::to_wstring(opId) + L" is not a lathe face" };
        auto& f = op.u.prm_lface;
        if (!std::isnan(p.roughStep)) { f.do_rough = true; f.rough_step = p.roughStep; }
        if (!std::isnan(p.finishStock)) f.stock_z = p.finishStock;
        Save(opId);
    }
}

namespace mcl
{
    // prm_lrough/prm_lfinish.direction: 0 = OD, 1 = ID. Our side: 1 = OD, 2 = ID.
    static short Direction(int side) { return side == 2 ? 1 : 0; }

    void SetRoughParams(int opId, const RoughParams& p)
    {
        operation& op = LiveOp(opId);
        if (op.opcode != TP_LROUGH) throw LatheError{ L"SdkError", L"Operation " + std::to_wstring(opId) + L" is not a lathe rough" };
        auto& r = op.u.prm_lrgh;
        if (p.side > 0) r.direction = Direction(p.side);
        if (!std::isnan(p.depthOfCut)) r.step = p.depthOfCut;
        if (!std::isnan(p.stockX)) r.stock_x = p.stockX;
        if (!std::isnan(p.stockZ)) r.stock_z = p.stockZ;
        // Stock recognition "use stock for outer boundary": rough from the stock, not from the chain's
        // largest diameter (the op's add defaults have it off, so the bar's OD was left uncut).
        op.cmn_lathe.analyze_stk = 1;
        Save(opId);
    }

    void SetFinishParams(int opId, const FinishParams& p)
    {
        operation& op = LiveOp(opId);
        if (op.opcode != TP_LFINISH) throw LatheError{ L"SdkError", L"Operation " + std::to_wstring(opId) + L" is not a lathe finish" };
        auto& f = op.u.prm_lfin;
        if (p.side > 0) f.direction = Direction(p.side);
        if (p.passes > 0) f.n_cuts = (short)p.passes;
        if (!std::isnan(p.stockX)) f.stock_x = p.stockX;
        if (!std::isnan(p.stockZ)) f.stock_z = p.stockZ;
        // Plunge into undercuts (a relief or groove in the profile), within the tool's clearance angles:
        // a finish pass that skips them leaves the part off size.
        f.plunge.allow_plunge = 1;
        static const short kComp[] = { 0, CC_COMPUTER, CC_CONTROL, CC_WEAR };
        if (p.comp > 0 && p.comp <= 3) op.cc.type = kComp[p.comp];
        Save(opId);
    }

    void SetGrooveParams(int opId, const GrooveParams& p)
    {
        operation& op = LiveOp(opId);
        if (op.opcode != TP_LPLUNGE_ROUGH) throw LatheError{ L"SdkError", L"Operation " + std::to_wstring(opId) + L" is not a lathe groove" };
        auto& g = op.u.prm_lgrv;
        // prm_groove_shape.direction: 0 = ID, 1 = OD, 2 = Face.
        static const short kDir[] = { -1, 1, 0, 2 };
        if (p.side >= 1 && p.side <= 3) g.shape.direction = kDir[p.side];
        if (!std::isnan(p.roughStep)) { g.rgh.step = p.roughStep; g.rgh.use_incr = 1; }
        if (p.finish >= 0) g.fin.do_finish = p.finish == 1;
        // Without a finish pass the rough is the last cut: it cuts to size unless stock is asked for. (Mastercam's
        // defaults leave .005 a side for the finish, which also can't fit a groove the insert's width.)
        if (!g.fin.do_finish) { g.rgh.stock_x = 0; g.rgh.stock_z = 0; }
        double& sx = g.fin.do_finish ? g.fin.stock_x : g.rgh.stock_x;
        double& sz = g.fin.do_finish ? g.fin.stock_z : g.rgh.stock_z;
        if (!std::isnan(p.stockX)) sx = p.stockX;
        if (!std::isnan(p.stockZ)) sz = p.stockZ;
        Save(opId);
    }

    void SetDrillParams(int opId, const DrillParams& p)
    {
        operation& op = LiveOp(opId);
        if (op.opcode != TP_LDRILL) throw LatheError{ L"SdkError", L"Operation " + std::to_wstring(opId) + L" is not a lathe drill" };
        auto& d = op.u.prm_ldrl;
        // prm_ldrill.cycle: 0 = drill, 1 = peck (full retract), 2 = chip break, 3 = tap (the template's peck posts as 1).
        if (p.cycle >= 1 && p.cycle <= 4) d.cycle = (short)(p.cycle - 1);
        if (!std::isnan(p.peck)) { d.peck1 = p.peck; d.peck2 = p.peck; }
        if (!std::isnan(p.dwell)) d.dwell = p.dwell;
        // "Adjust depth per drill tip": depth is where the full diameter reaches. With it on, Mastercam also adds the
        // break-through amount (a defaults value) to the depth; a hole drilled to a depth is blind, so no break-through.
        d.drill_tip = p.depthAtTip == 0;
        if (d.drill_tip) d.brk_thru = 0;
        // Depth as an absolute Z; top of stock at the start Z.
        op.cmn.depth = p.depth;
        op.cmn.depth_inc = false;
        op.cmn.depth_pt = false;
        op.cmn.top_stock = p.startZ;
        op.cmn.top_stock_inc = false;
        Save(opId);
    }
}
