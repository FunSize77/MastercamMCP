// Part setup through the SDK: lathe tools from libraries, Mastercam's folders and units. Compiled without /clr.
#include "pch.h"
#include "Native.h"
#include "NativeInternal.h"
#include "TlCore/ToolLibrarySystem_CH.h"
#include "TlCore/TlMgr_CH.h"
#include "TlCore/TlToolLathe_CH.h"
#include "Tool/IToolSystem_CH.h"
#include "GUI/Mastercam_CH.h"
#include "GUI/OpGroupsAPI_CH.h"
#include "Graphics/OpmanGUI_CH.h"
#include "Core/TpVars_CH.h"
#include "Core/AssocDel_CH.h"
#include "AssocHok_CH.h"

namespace mcl
{
    using namespace Cnc::Tool;

    static ToolInfo Describe(const TlToolLatheCPtr& t)
    {
        return ToolInfo{ (int)t->GetToolNumber(), (int)t->GetSlot(), (int)t->GetToolOffsetNum(), std::wstring((LPCTSTR)t->GetName()) };
    }

    std::vector<ToolInfo> ListLatheTools()
    {
        std::vector<ToolInfo> out;
        for (auto& t : GetToolSystem()->GetLatheTools())
            if (t) out.push_back(Describe(t));
        return out;
    }

    AddedTool AddLibraryTool(const std::wstring& path, int number, const std::wstring& name, int partNumber)
    {
        ActiveLatheGroup();   // lathe tools belong to a lathe machine group
        if (GetFileAttributesW(path.c_str()) == INVALID_FILE_ATTRIBUTES)   // OpenLibrary would create it
            throw LatheError{ L"ToolFailed", L"Tool library not found: " + path };
        ToolLibrarySystem lib;
        if (!lib.OpenLibrary(path.c_str(), false, false))
            throw LatheError{ L"ToolFailed", L"Mastercam could not open the tool library " + path };
        TlMgr mgr;
        bool got = lib.GetAllLatheTools(mgr);
        lib.CloseLibrary();
        if (!got)
            throw LatheError{ L"ToolFailed", L"Mastercam could not read the lathe tools in " + path };

        TlToolLatheCPtr found;
        for (auto& t : mgr.GetLatheTools())
        {
            if (!t) continue;
            if (number > 0 ? t->GetToolNumber() == number : t->GetName().CompareNoCase(name.c_str()) == 0) { found = t; break; }
        }
        if (!found)
            throw LatheError{ L"ToolFailed", L"No lathe tool " + (number > 0 ? L"number " + std::to_wstring(number) : L"named '" + name + L"'") + L" in " + path };

        // The number it gets in the part: the one asked for, else the library's. The same tool already there is reused;
        // a different tool with that number moves this one to the next free number.
        int want = partNumber > 0 ? partNumber : (int)found->GetToolNumber();
        auto inPart = ListLatheTools();
        CString foundName = found->GetName();
        for (auto& t : inPart)
            if (t.number == want && foundName.CompareNoCase(t.name.c_str()) == 0)
                return AddedTool{ t, false, false };
        int use = want;
        auto taken = [&](int n) { for (auto& t : inPart) if (t.number == n) return true; return false; };
        while (taken(use)) use++;

        TlToolLathePtr copy;
        if (!mgr.Find(found->GetID(), copy) || !copy)
            throw LatheError{ L"ToolFailed", L"Mastercam could not copy the library tool" };
        copy->SetToolNumber(use);
        copy->SetToolOffsetNum(use);
        if (!GetToolSystem()->Add(copy))
            throw LatheError{ L"ToolFailed", L"Mastercam did not add the tool to the part" };
        return AddedTool{ Describe(copy), true, use != want };
    }

    StockDef GetStock()
    {
        op_group* g = ActiveLatheGroup();
        const auto& p = g->ogi.pg3;
        const auto& d = p.stock_def[0];
        StockDef s;
        s.defined = p.lstock_id[0] > 0;
        s.od = d.od; s.id = d.id; s.length = d.length; s.zFace = d.refAtMaxZ ? d.refZ : d.refZ + d.length;
        return s;
    }

    std::wstring SharedDir()
    {
        auto* app = GetMastercamApp();
        if (!app) throw LatheError{ L"SdkError", L"Mastercam's application object is not available" };
        return std::wstring((LPCTSTR)app->GetDir(APP_DIR_SHARED));
    }

    bool PartIsMetric() { return ::IsMetric() == TRUE; }

    // ------------------------------------------------------------------ lathe stock
    // A lathe machine group's stock is a lathe boundary entity (LBDRY_ID): an outline in (Z, radius), scaled by
    // kBoundaryScale, that the group points to (pg3.lstock_id[0]); stock_def[0] keeps the bar's sizes for the dialog.
    // Operations take their remaining stock from it when they regenerate.
    static const double kBoundaryScale = 1000.0;
    static const long kGroupLevelBoundary = 2147483647;    // lathe_bdry.op_idn of a group's own boundaries
    static const MC_BYTE kLeftStock = 0;

    op_group* ActiveLatheGroup()
    {
        op_group* g = OMgetActiveMachineGroup(false);
        if (!g) throw LatheError{ L"NotLathe", L"There is no active machine group. Create a lathe one with create_machine_group product=lathe." };
        if (g->product != PRODUCT_LATHE)
            throw LatheError{ L"NotLathe", L"The active machine group is not a lathe group. Create or activate a lathe machine group first." };
        return g;
    }

    static bool FindAssoc(long entIdn, long assocId, ent& out)
    {
        Cnc::Lib::Database::DbId ptr = db_start, eptr, last;
        for (int guard = 0; guard < 1000000; guard++)
        {
            bool ok = false;
            get_ent_assoc(&ptr, &eptr, &out, assocId, &ok);
            if (!ok || eptr == last) return false;
            last = eptr;
            if (out.ent_idn == entIdn) return true;
        }
        return false;
    }

    StockResult SetStock(double odRadius, double idRadius, double zFace, double length)
    {
        op_group* g = ActiveLatheGroup();
        const double s = kBoundaryScale;
        double z0 = (zFace - length) * s, z1 = zFace * s, r0 = idRadius * s, r1 = odRadius * s;
        // Counter-clockwise outline, as Mastercam draws its own: chuck end, OD, face, back along the axis (or bore).
        double pts[5][2] = { { z0, r0 }, { z0, r1 }, { z1, r1 }, { z1, r0 }, { z0, r0 } };
        std::vector<tp_ent> outline(4);
        for (int i = 0; i < 4; i++)
        {
            ZeroMemory(&outline[i], sizeof(tp_ent));
            outline[i].id = L_ID;
            outline[i].source = 3;
            outline[i].u.li.e1[0] = pts[i][0]; outline[i].u.li.e1[1] = pts[i][1];
            outline[i].u.li.e2[0] = pts[i + 1][0]; outline[i].u.li.e2[1] = pts[i + 1][1];
        }
        auto e = std::make_unique<ent>();
        ZeroMemory(e.get(), sizeof(ent));
        e->id = 0x4000;   // as Mastercam's own boundary entities
        auto& b = e->u.lbdry;
        b.nRec = (long)outline.size();
        b.type = kLeftStock;
        b.valid = true;
        b.op_idn = kGroupLevelBoundary;
        b.view_n = 1;
        b.scale = s;
        b.ram = true;
        b.view_m[0][0] = b.view_m[1][1] = b.view_m[2][2] = 1;
        b.bdryEnts = outline.data();   // store_ent_assoc copies the list
        Cnc::Lib::Database::DbId dbid;
        bool ok = false;
        store_ent_assoc(e.get(), &dbid, LBDRY_ID, &ok);
        if (!ok) throw LatheError{ L"StockFailed", L"Mastercam did not store the stock boundary" };

        op_group copy = *g;
        auto& p = copy.ogi.pg3;
        long old = p.lstock_id[0];
        p.lstock_id[0] = e->ent_idn;
        p.show_stock[0] = true;
        auto& def = p.stock_def[0];
        def.od = odRadius * 2; def.id = idRadius * 2; def.length = length; def.refZ = zFace; def.refAtMaxZ = true;
        def.holeInStock = idRadius > 0; def.useMargins = false;
        if (!Cnc::OpMgr::OpGroupsAPI::UpdateGroup(copy))
            throw LatheError{ L"StockFailed", L"Mastercam did not accept the machine group's new stock" };

        // The replaced boundary is no longer referenced: remove it.
        if (old > 0 && old != e->ent_idn)
        {
            auto o = std::make_unique<ent>();
            bool deleted = false;
            if (FindAssoc(old, LBDRY_ID, *o)) delete_ent_assoc(o.get(), &deleted, false, false, false);
        }

        // Lathe operations in the group take their stock from it: mark them for regeneration.
        StockResult r{ e->ent_idn, {} };
        auto& list = TpMainOpMgr.GetMainOpList();
        for (int i = 0; i < list.GetSize(); i++)
        {
            operation* op = list[i];
            if (!op || op->cmn.grp_idn == 0) continue;
            op_group* root = Cnc::OpMgr::OpGroupsAPI::GetRootGroupPtr(op->cmn.grp_idn);
            if (!root || root->grp_idn != g->grp_idn) continue;
            if (OpManager(op, OPMGR_NCI_FLAG)) r.markedDirty.push_back(op->op_idn);
        }
        return r;
    }
}
