// The managed facade of the lathe bridge (/clr:netcore): the only managed file. It converts between .NET and the
// native layer (Native.h) and turns native failures into LatheException.
#include "Native.h"
#include <vcclr.h>

using namespace System;

namespace McamMcp::Lathe
{
    public value struct LatheOpInfo
    {
        int Id;
        int OpCode;
        String^ Comment;
        int ToolNumber;
        bool Dirty;
    };

    public value struct LatheToolInfo
    {
        int Number;
        int Slot;
        int Offset;
        String^ Name;
    };

    public value struct AddedLatheTool
    {
        LatheToolInfo Tool;
        bool Added;
        bool Renumbered;
    };

    /// The ends of a chain, as lathe radius and Z.
    public value struct ChainEnds
    {
        double R0;
        double Z0;
        double R1;
        double Z1;
    };

    /// Rough parameters: NaN (or 0) keeps Mastercam's default. Side: 1 = OD, 2 = ID.
    public value struct RoughParams
    {
        int Side;
        double DepthOfCut;
        double StockX;
        double StockZ;
    };

    /// Finish parameters: NaN (or 0) keeps Mastercam's default. Side: 1 = OD, 2 = ID. Comp: 1 = computer,
    /// 2 = control, 3 = wear.
    /// Groove parameters. Side 0 = default, 1 = OD, 2 = ID, 3 = face; Finish -1 = default, 0 = off, 1 = on; NaN = default.
    public value struct GrooveParams
    {
        int Side;
        double RoughStep;
        int Finish;
        double StockX;
        double StockZ;
    };

    /// Drill parameters. Depth is an absolute Z; DepthAtTip 1 = tip, 0 = full diameter; Cycle 0 = default, 1 = drill,
    /// 2 = peck, 3 = chip break, 4 = tap; NaN = default.
    public value struct DrillParams
    {
        double StartZ;
        double Depth;
        int DepthAtTip;
        int Cycle;
        double Peck;
        double Dwell;
    };

    public value struct FinishParams
    {
        int Side;
        int Passes;
        double StockX;
        double StockZ;
        int Comp;
    };

    public value struct LatheStockResult
    {
        long long BoundaryId;
        array<int>^ MarkedDirty;
    };

    /// What every create call takes. Zero (or null) keeps Mastercam's default; Coolant: 0 = default, 1 = off,
    /// 2 = flood, 3 = mist, 4 = through the tool.
    public value struct OpCommon
    {
        int ToolNumber;
        String^ Name;
        double Css;
        double Rpm;
        double MaxRpm;
        double FeedPerRev;
        int Coolant;
    };

    /// Face parameters; NaN keeps Mastercam's default.
    public value struct FaceParams
    {
        double RoughStep;
        double FinishStock;
    };

    public value struct LatheStock
    {
        bool Defined;
        double Od;
        double Id;
        double Length;
        double ZFace;
    };

    public value struct RegenResult
    {
        bool Ok;
        int NciMoves;
        array<int>^ Earlier;
    };

    public ref class LatheException : Exception
    {
    public:
        LatheException(String^ code, String^ message) : Exception(message) { Code = code; }
        property String^ Code;
    };

    static String^ ToManaged(const std::wstring& s) { return gcnew String(s.c_str()); }

    static std::wstring ToNative(String^ s)
    {
        if (s == nullptr) return {};
        pin_ptr<const wchar_t> p = PtrToStringChars(s);
        return std::wstring(p, s->Length);
    }

    static LatheToolInfo ToManaged(const mcl::ToolInfo& t)
    {
        LatheToolInfo r;
        r.Number = t.number; r.Slot = t.slot; r.Offset = t.offset; r.Name = ToManaged(t.name);
        return r;
    }

    static LatheException^ ToManaged(const mcl::LatheError& e) { return gcnew LatheException(ToManaged(e.code), ToManaged(e.message)); }

    static std::vector<int> Ids(array<int>^ ids)
    {
        std::vector<int> v;
        if (ids != nullptr) for each (int i in ids) v.push_back(i);
        return v;
    }

    public ref class Lathe abstract sealed
    {
    public:
        static String^ Version() { return "1.3.0"; }

        static array<LatheOpInfo>^ ListOperations()
        {
            std::vector<mcl::OpInfo> ops;
            try { ops = mcl::ListOperations(); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
            auto result = gcnew array<LatheOpInfo>((int)ops.size());
            for (int i = 0; i < (int)ops.size(); i++)
            {
                result[i].Id = ops[i].id;
                result[i].OpCode = ops[i].opcode;
                result[i].Comment = ToManaged(ops[i].comment);
                result[i].ToolNumber = ops[i].tool;
                result[i].Dirty = ops[i].dirty;
            }
            return result;
        }

        /// The lathe tools in the part.
        static array<LatheToolInfo>^ ListTools()
        {
            std::vector<mcl::ToolInfo> tools;
            try { tools = mcl::ListLatheTools(); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
            auto result = gcnew array<LatheToolInfo>((int)tools.size());
            for (int i = 0; i < (int)tools.size(); i++) result[i] = ToManaged(tools[i]);
            return result;
        }

        /// Copies a lathe tool from a .tooldb into the part (see mcl::AddLibraryTool).
        static AddedLatheTool AddLibraryTool(String^ libraryPath, int libraryNumber, String^ name, int partNumber)
        {
            try
            {
                auto a = mcl::AddLibraryTool(ToNative(libraryPath), libraryNumber, ToNative(name), partNumber);
                AddedLatheTool r;
                r.Tool = ToManaged(a.tool); r.Added = a.added; r.Renumbered = a.renumbered;
                return r;
            }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Sets the active lathe machine group's stock (radii, in part units); see mcl::SetStock.
        static LatheStockResult SetStock(double odRadius, double idRadius, double zFace, double length)
        {
            try
            {
                auto r = mcl::SetStock(odRadius, idRadius, zFace, length);
                LatheStockResult m;
                m.BoundaryId = r.boundaryId;
                m.MarkedDirty = gcnew array<int>((int)r.markedDirty.size());
                for (int i = 0; i < (int)r.markedDirty.size(); i++) m.MarkedDirty[i] = r.markedDirty[i];
                return m;
            }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// The active lathe group's stock.
        static LatheStock GetStock()
        {
            try
            {
                auto n = mcl::GetStock();
                LatheStock s;
                s.Defined = n.defined; s.Od = n.od; s.Id = n.id; s.Length = n.length; s.ZFace = n.zFace;
                return s;
            }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Mastercam's Shared folder.
        static String^ SharedDir()
        {
            try { return ToManaged(mcl::SharedDir()); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// The part's units.
        static bool IsMetric() { return mcl::PartIsMetric(); }

        /// Op codes for CreateOperation (Mastercam's TP_L* values).
        literal int OpFace = 66;
        literal int OpRough = 60;
        literal int OpFinish = 61;
        literal int OpGroove = 68;   // TP_LPLUNGE_ROUGH: the UI's Groove (TP_LGROOVE, 62, is the older op)
        literal int OpDrill = 64;    // TP_LDRILL

        /// Adds an operation at the end of the active lathe machine group (see mcl::CreateOperation); returns its id.
        static int CreateOperation(int opCode, OpCommon c)
        {
            mcl::OpCommon n;
            n.toolNumber = c.ToolNumber; n.name = ToNative(c.Name); n.css = c.Css; n.rpm = c.Rpm; n.maxRpm = c.MaxRpm;
            n.feedPerRev = c.FeedPerRev; n.coolant = c.Coolant;
            try { return mcl::CreateOperation(opCode, n); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Stores [radius1, z1, radius2, z2, ...] as the operation's points.
        static void SetPoints(int opId, array<double>^ radiusZ)
        {
            std::vector<double> v;
            if (radiusZ != nullptr) for each (double d in radiusZ) v.push_back(d);
            try { mcl::SetPoints(opId, v); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        static void SetFaceParams(int opId, FaceParams p)
        {
            try { mcl::SetFaceParams(opId, mcl::FaceParams{ p.RoughStep, p.FinishStock }); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Checks entities make one open chain of lathe-plane curves (see mcl::CheckChain); returns its ends.
        static ChainEnds CheckChain(array<int>^ entityIds)
        {
            try
            {
                auto e = mcl::CheckChain(Ids(entityIds));
                ChainEnds r;
                r.R0 = e.r0; r.Z0 = e.z0; r.R1 = e.r1; r.Z1 = e.z1;
                return r;
            }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Chains the entities onto the operation, starting at the end nearest (startRadius, startZ).
        static void AttachChain(int opId, array<int>^ entityIds, double startRadius, double startZ)
        {
            try { mcl::AttachChain(opId, Ids(entityIds), startRadius, startZ); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        static void SetRoughParams(int opId, RoughParams p)
        {
            try { mcl::SetRoughParams(opId, mcl::RoughParams{ p.Side, p.DepthOfCut, p.StockX, p.StockZ }); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        static void SetFinishParams(int opId, FinishParams p)
        {
            try { mcl::SetFinishParams(opId, mcl::FinishParams{ p.Side, p.Passes, p.StockX, p.StockZ, p.Comp }); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        static void SetDrillParams(int opId, DrillParams p)
        {
            try { mcl::SetDrillParams(opId, mcl::DrillParams{ p.StartZ, p.Depth, p.DepthAtTip, p.Cycle, p.Peck, p.Dwell }); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        static void SetGrooveParams(int opId, GrooveParams p)
        {
            try { mcl::SetGrooveParams(opId, mcl::GrooveParams{ p.Side, p.RoughStep, p.Finish, p.StockX, p.StockZ }); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Regenerates the dirty operations before it in its group, then the operation (see mcl::Regenerate).
        static RegenResult Regenerate(int opId)
        {
            try
            {
                auto r = mcl::Regenerate(opId);
                RegenResult m;
                m.Ok = r.ok; m.NciMoves = r.nciMoves;
                m.Earlier = gcnew array<int>((int)r.earlier.size());
                for (int i = 0; i < (int)r.earlier.size(); i++) m.Earlier[i] = r.earlier[i];
                return m;
            }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }

        /// Deletes an operation; false when there is no such operation.
        static bool DeleteOperation(int id)
        {
            try { return mcl::DeleteOperation(id); }
            catch (const mcl::LatheError& e) { throw ToManaged(e); }
        }
    };
}
