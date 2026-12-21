// Operation list access through the SDK. Compiled without /clr.
#include "pch.h"
#include "Native.h"
#include "NativeInternal.h"
#include "AssocHok_CH.h"
#include "TlCore/TlToolLathe_CH.h"
#include "Tool/IToolSystem_CH.h"
#include "GUI/OpGroupsAPI_CH.h"
#include "GUI/PlaneVars_CH.h"
#include "GUI/Plane_CH.h"
#include "Core/OpBnciMap_CH.h"

namespace mcl
{
    std::vector<OpInfo> ListOperations()
    {
        std::vector<OpInfo> out;
        auto& list = TpMainOpMgr.GetMainOpList();
        for (int i = 0; i < list.GetSize(); i++)
        {
            operation* op = list[i];
            if (!op) continue;
            OpInfo o;
            o.id = op->op_idn;
            o.opcode = (int)op->opcode;
            o.comment = op->comment;
            o.tool = op->tl.tlno;
            o.dirty = op->db.nci_flag;
            out.push_back(std::move(o));
        }
        return out;
    }
}

namespace mcl
{
    operation* FindOp(int id)
    {
        auto& list = TpMainOpMgr.GetMainOpList();
        for (int i = 0; i < list.GetSize(); i++)
            if (list[i] && list[i]->op_idn == id) return list[i];
        return nullptr;
    }

    /// Runs one operation_manager mode on a copy of the live operation (the manager may rewrite the struct it gets).
    bool OpManager(operation* op, short mode)
    {
        auto copy = std::make_unique<operation>(*op);
        Cnc::Lib::Database::DbId eptr;
        bool ok = false;
        operation_manager(copy.get(), mode, &eptr, &ok);
        return ok;
    }

    bool DeleteOperation(int id)
    {
        operation* op = FindOp(id);
        if (!op) return false;
        if (!OpManager(op, OPMGR_DELETE))
            throw LatheError{ L"SdkError", L"Mastercam did not delete operation " + std::to_wstring(id) };
        return FindOp(id) == nullptr;
    }
}

// ------------------------------------------------------------------ creating and regenerating operations
namespace mcl
{
    using namespace Cnc::Tool;

    /// Sets an operation view from a named plane (its matrix and world origin).
    static bool SetView(op_view& v, long planeId)
    {
        const Plane* p = Cnc::Globals::Planes::GetPlanes().GetPlanePtrByID(planeId);
        if (!p) return false;
        v.on = true;
        v.m_PlaneID = (short)planeId;
        v.woff_n = -1;
        p->GetMatrix33(v.m);
        p_3d o{};
        p->GetOriginInWorldCoordinates(o);
        v.origin[0] = o[0]; v.origin[1] = o[1]; v.origin[2] = o[2];
        return true;
    }

    static long RootGroup(const operation* op)
    {
        if (!op || op->cmn.grp_idn == 0) return 0;
        op_group* root = Cnc::OpMgr::OpGroupsAPI::GetRootGroupPtr(op->cmn.grp_idn);
        return root ? root->grp_idn : 0;
    }

    int CreateOperation(int opCode, const OpCommon& c)
    {
        ActiveLatheGroup();
        // The tool first, so that a bad tool adds no operation.
        auto* ts = GetToolSystem();
        long slot = -1;
        for (auto& t : ts->GetLatheTools())
            if (t && t->GetToolNumber() == c.toolNumber) { slot = t->GetSlot(); break; }
        ILToolCPtr tool;
        if (slot < 0 || !ts->Find((int)slot, tool) || !tool)
            throw LatheError{ L"ToolFailed", L"No lathe tool " + std::to_wstring(c.toolNumber) + L" in the part" };

        auto init = std::make_unique<operation>();
        ZeroMemory(init.get(), sizeof(operation));
        init->opcode = (TP_OPCODE)opCode;
        Cnc::Lib::Database::DbId eptr;
        bool ok = false;
        operation_manager(init.get(), OPMGR_INIT_ADD, &eptr, &ok);
        operation* op = ok ? FindOp(init->op_idn) : nullptr;
        if (!op) throw LatheError{ L"CreateFailed", L"Mastercam did not add the operation" };
        int id = op->op_idn;

        if (!ts->AssignToOperation(*tool, *op, 0, true, true, 1))
        {
            DeleteOperation(id);
            throw LatheError{ L"ToolFailed", L"Mastercam did not assign lathe tool " + std::to_wstring(c.toolNumber) + L" to the operation" };
        }
        // Lathe planes, not the current graphics planes: XZ turning (the tool plane has the identity matrix, as
        // Mastercam's "Lathe upper left"), construction plane and WCS "Lathe Z = World Z".
        const long lathePlane = (long)ReservedPlanes::TypeID::Lathe_Z_Equals_World_Z, top = (long)ReservedPlanes::TypeID::Top;
        if (!SetView(op->tpln, top) || !SetView(op->cpln, lathePlane) || !SetView(op->WCS, lathePlane))
        {
            DeleteOperation(id);
            throw LatheError{ L"CreateFailed", L"The part has no lathe planes (Top and Lathe Z = World Z)" };
        }
        ApplyCommon(*op, c);
        if (!OpManager(op, OPMGR_REWRITE) || !OpManager(FindOp(id), OPMGR_NCI_FLAG))
            throw LatheError{ L"CreateFailed", L"Mastercam did not save operation " + std::to_wstring(id) };
        return id;
    }

    static int CountMoves(int opId)
    {
        OpBnciMap map(
            [opId](const operation& o) { return o.op_idn == opId; },
            [](const nci_bin& b) { return b.gcode == NCI_RAPID || b.gcode == NCI_LINEAR || b.gcode == NCI_ARC_CW || b.gcode == NCI_ARC_CCW || b.gcode == NCI_5AX_LINEAR; });
        const auto* d = map.GetOpData(opId);
        return d ? (int)d->m_BnciLines.size() : 0;
    }

    RegenResult Regenerate(int opId)
    {
        operation* op = FindOp(opId);
        if (!op) throw LatheError{ L"NotFound", L"No operation " + std::to_wstring(opId) };
        RegenResult r;
        long group = RootGroup(op);
        std::vector<int> before;
        auto& list = TpMainOpMgr.GetMainOpList();
        for (int i = 0; i < list.GetSize(); i++)
        {
            operation* o = list[i];
            if (!o) continue;
            if (o->op_idn == opId) break;
            if (o->db.nci_flag && RootGroup(o) == group) before.push_back(o->op_idn);
        }
        for (int id : before)
            if (operation* o = FindOp(id)) { OpManager(o, OPMGR_NCI_REGEN); r.earlier.push_back(id); }
        op = FindOp(opId);
        if (!op) throw LatheError{ L"NotFound", L"Operation " + std::to_wstring(opId) + L" disappeared while regenerating" };
        OpManager(op, OPMGR_NCI_REGEN);
        op = FindOp(opId);
        r.ok = op && !op->db.nci_flag;
        r.nciMoves = r.ok ? CountMoves(opId) : 0;
        return r;
    }
}
