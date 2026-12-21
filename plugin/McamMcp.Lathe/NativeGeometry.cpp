// Operation geometry: points stored as toolpath entities. Compiled without /clr.
#include "pch.h"
#include "Native.h"
#include "NativeInternal.h"
#include "AssocHok_CH.h"
#include "Graphics/GrVars_CH.h"
#include "CoreBase/BaseVars_CH.h"
#include "Core/Chain_CH.h"
#include "Core/Assoc_CH.h"
#include "Graphics/OpmanGUI_CH.h"
#include <cmath>
#include <map>

namespace mcl
{
    // Values Mastercam gives a point it stores itself: the point method, and "not set" for the per-point drill
    // overrides (clearance, retract, feed, dwell, coolant, jump height, depth).
    static const MC_BYTE kPointMethod = 80;
    static const double kUnset = 1e38;

    void SetPoints(int opId, const std::vector<double>& radiusZ)
    {
        operation* op = FindOp(opId);
        if (!op) throw LatheError{ L"NotFound", L"No operation " + std::to_wstring(opId) };
        if (radiusZ.empty() || radiusZ.size() % 2 != 0)
            throw LatheError{ L"GeometryFailed", L"Points come as [radius, z] pairs" };
        int stored = 0;
        for (size_t i = 0; i < radiusZ.size(); i += 2)
        {
            auto e = std::make_unique<ent>();
            ZeroMemory(e.get(), sizeof(ent));
            e->id = 0x4000;   // as Mastercam's own toolpath entities
            e->color = main_color;
            e->level = main_level;
            auto& tp = e->u.tp;
            tp.op_idn = opId;
            tp.optr = op->eptr;
            tp.id = P_ID;
            tp.sel_id = P_ID;
            tp.tp_id = TP_PT_PT;
            auto& p = tp.u.pt;
            p.pt[0] = radiusZ[i];       // world X = lathe radius
            p.pt[1] = 0;
            p.pt[2] = radiusZ[i + 1];   // world Z = lathe Z
            p.pt_method = kPointMethod;
            p.jump_hgt = -kUnset;
            p.z_depth = kUnset;
            p.clearance_pln = p.retract_pln = p.feed_rate = p.dwell = -kUnset;
            p.coolant = -1;
            Cnc::Lib::Database::DbId d;
            bool ok = false;
            store_ent_assoc(e.get(), &d, TP_ID, &ok);
            if (!ok) throw LatheError{ L"GeometryFailed", L"Mastercam did not store point " + std::to_wstring(i / 2 + 1) + L" of operation " + std::to_wstring(opId) };
            stored++;
            op = FindOp(opId);
        }
        op->db.ent_count += stored;
        if (!OpManager(op, OPMGR_REWRITE) || !OpManager(FindOp(opId), OPMGR_NCI_FLAG))
            throw LatheError{ L"GeometryFailed", L"Mastercam did not save the points of operation " + std::to_wstring(opId) };
    }
}

// ------------------------------------------------------------------ chains
namespace mcl
{
    static const double kPlaneTol = 1e-4;   // part units: how far off Y = 0 a lathe profile may be

    static std::wstring IdList(const std::vector<int>& ids)
    {
        std::wstring s;
        for (int id : ids) s += (s.empty() ? L"" : L", ") + std::to_wstring(id);
        return L"[" + s + L"]";
    }

    /// The entities with these ids (any level, shown or not); ids not found are left out.
    static std::map<int, ent> FindEntities(const std::vector<int>& ids)
    {
        std::map<int, ent> found;
        for (int id : ids)
        {
            if (found.count(id)) continue;
            auto e = std::make_unique<ent>();
            bool ok = false;
            GetEntityByID(id, *e, &ok);
            if (ok && e->ent_idn == id) found[id] = *e;
        }
        return found;
    }

    static bool OnPlane(const p_3d& p) { return std::fabs(p[1]) <= kPlaneTol; }

    /// A curve lies in the lathe plane: its ends (and an arc's centre) at Y = 0, and an arc drawn in a plane whose
    /// normal is world Y. Splines are checked at their ends only.
    static bool InLathePlane(const ent& e)
    {
        if (e.id == L_ID) return OnPlane(e.u.li.e1) && OnPlane(e.u.li.e2);
        if (e.id == A_ID)
        {
            // Mastercam keeps an arc's end points in world coordinates and its centre in the coordinates of the view
            // it was drawn in (c[2] = depth along the view's normal). In the lathe plane: the view's normal is world
            // Y, the end points are at Y = 0, and the depth is 0.
            if (!OnPlane(e.u.ar.ep1) || !OnPlane(e.u.ar.ep2)) return false;
            matrix_33 m;
            if (!get_view_matrix(e.u.ar.view, m)) return false;
            return std::fabs(std::fabs(m[2][1]) - 1) < 1e-6 && std::fabs(e.u.ar.c[2]) <= kPlaneTol;
        }
        return true;   // splines: the chain's ends are checked
    }

    /// Chains the entities (checked first). The caller owns the returned chain.
    static CHAIN* BuildChain(const std::vector<int>& ids)
    {
        if (ids.empty()) throw LatheError{ L"GeometryFailed", L"The chain has no entities" };
        auto found = FindEntities(ids);
        std::vector<int> missing, notCurves, offPlane;
        for (int id : ids)
        {
            auto it = found.find(id);
            if (it == found.end()) missing.push_back(id);
            else if (!(it->second.id & (L_ID | A_ID | S_ID | NB_ID))) notCurves.push_back(id);
            else if (!InLathePlane(it->second)) offPlane.push_back(id);
        }
        if (!missing.empty()) throw LatheError{ L"GeometryFailed", L"Entities " + IdList(missing) + L" are not curves in the part (solids, surfaces and deleted ids can't be chained): a lathe chain is the part's profile lines, arcs or splines" };
        if (!notCurves.empty()) throw LatheError{ L"GeometryFailed", L"Entities " + IdList(notCurves) + L" are not lines, arcs or splines: a lathe chain is the part's profile curves" };
        if (!offPlane.empty()) throw LatheError{ L"GeometryFailed", L"Entities " + IdList(offPlane) + L" are not in the lathe plane (world XZ, Y = 0: X is the radius, Z the spindle axis)" };

        std::vector<ent> sel;
        for (auto& kv : found)
        {
            ent e = kv.second;
            sel_bit_turn_on(&e, TEMP2_BIT);
            write_ent_sel(&e, e.eptr);
            sel.push_back(e);
        }
        CHAIN* chains = nullptr;
        short r = chain_all_selected(&chains, false, true);
        for (auto& e : sel) { sel_bit_turn_off(&e, TEMP2_BIT); write_ent_sel(&e, e.eptr); }
        int n = 0, ents = 0;
        for (CHAIN* c = chains; c; c = c->next) n++;
        if (r != CHAIN_OK || n != 1)
        {
            if (chains) free_chains(&chains);
            throw LatheError{ L"GeometryFailed", L"Entities " + IdList(ids) + L" make " + std::to_wstring(n) + L" chains, not one: they must join end to end" };
        }
        for (CHAIN_ENT* ce = chains->start; ce; ce = ce->next) if (ce->id == CHN_CURVE) ents++;
        if (chains->closed || ents != (int)found.size())
        {
            std::wstring why = ents != (int)found.size()
                ? L" do not make one chain without branches"
                : L" make a closed chain: give the open profile (the part's outline from face to chuck), not a closed shape";
            free_chains(&chains);
            throw LatheError{ L"GeometryFailed", L"Entities " + IdList(ids) + why };
        }
        p_3d a, b;
        chain_endpoint(chains, 0, a);
        chain_endpoint(chains, 1, b);
        if (!OnPlane(a) || !OnPlane(b))
        {
            free_chains(&chains);
            throw LatheError{ L"GeometryFailed", L"The chain of " + IdList(ids) + L" does not end in the lathe plane (world XZ, Y = 0)" };
        }
        return chains;
    }

    ChainEnds CheckChain(const std::vector<int>& ids)
    {
        CHAIN* c = BuildChain(ids);
        p_3d a, b;
        chain_endpoint(c, 0, a);
        chain_endpoint(c, 1, b);
        free_chains(&c);
        return ChainEnds{ a[0], a[2], b[0], b[2] };
    }

    void AttachChain(int opId, const std::vector<int>& ids, double startRadius, double startZ)
    {
        if (!FindOp(opId)) throw LatheError{ L"NotFound", L"No operation " + std::to_wstring(opId) };
        CHAIN* c = BuildChain(ids);
        p_3d a, b;
        chain_endpoint(c, 0, a);
        chain_endpoint(c, 1, b);
        auto d2 = [&](const p_3d& p) { return (p[0] - startRadius) * (p[0] - startRadius) + (p[2] - startZ) * (p[2] - startZ); };
        if (d2(b) < d2(a)) reverse_chain(c);
        chain_manager_info cmi{};
        cmi.op_idn = opId;
        cmi.chns = c;
        cmi.mode = CHNMGR_ADD;
        bool ok = false;
        chain_manager(&cmi, TP_CHN_DRIVE, &ok);   // as Mastercam's sample: the chain list goes to the manager
        if (!ok) throw LatheError{ L"GeometryFailed", L"Mastercam did not attach the chain to operation " + std::to_wstring(opId) };
        operation* op = FindOp(opId);
        if (op && op->opcode == TP_LFINISH && !op->u.prm_lfin.use_chain)
        {
            op->u.prm_lfin.use_chain = true;   // finish its own chain, not another op's profile
            OpManager(op, OPMGR_REWRITE);
        }
        if (!OpManager(FindOp(opId), OPMGR_NCI_FLAG))
            throw LatheError{ L"GeometryFailed", L"Mastercam did not save the chain of operation " + std::to_wstring(opId) };
    }
}
