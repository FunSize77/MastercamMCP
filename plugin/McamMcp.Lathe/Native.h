// The native lathe layer, as seen by the managed facade (Lathe.cpp). Plain C++ only: no MFC, no SDK types, so the
// /clr:netcore file can include it.
#pragma once
#include <string>
#include <vector>

namespace mcl
{
    /// A failure in the native layer. code is one of NotFound, CreateFailed, GeometryFailed, RegenFailed,
    /// EmptyToolpath, ToolFailed, StockFailed, NotLathe, SdkError.
    struct LatheError
    {
        std::wstring code;
        std::wstring message;
    };

    struct OpInfo
    {
        int id = 0;
        int opcode = 0;
        std::wstring comment;
        int tool = 0;
        bool dirty = false;
    };

    /// Every operation in the part's operation list (lathe and others), in list order.
    std::vector<OpInfo> ListOperations();

    struct ToolInfo
    {
        int number = 0;
        int slot = 0;
        int offset = 0;
        std::wstring name;
    };

    struct AddedTool
    {
        ToolInfo tool;
        bool added = false;        ///< false: the same tool was already in the part and is reused
        bool renumbered = false;   ///< the number asked for (or the library's) belonged to a different tool
    };

    /// The lathe tools in the part (the add-in API does not list them).
    std::vector<ToolInfo> ListLatheTools();

    /// Copies a lathe tool from a .tooldb into the part, found by number (number > 0) or else by name. It gets
    /// partNumber (or, when partNumber <= 0, its library number), or the next free number if a different tool has it.
    AddedTool AddLibraryTool(const std::wstring& path, int number, const std::wstring& name, int partNumber);

    struct StockResult
    {
        long boundaryId = 0;            ///< the new stock boundary entity
        std::vector<int> markedDirty;   ///< operations of the group marked for regeneration
    };

    /// Sets the active lathe machine group's stock to a bar (idRadius 0) or tube on the spindle axis, from
    /// zFace - length to zFace. NotLathe when the active machine group is not a lathe group.
    StockResult SetStock(double odRadius, double idRadius, double zFace, double length);

    struct StockDef
    {
        bool defined = false;   ///< the group has a stock boundary
        double od = 0, id = 0, length = 0, zFace = 0;   ///< diameters, as the stock dialog shows them
    };

    /// The active lathe machine group's stock. NotLathe when the active group is not lathe.
    StockDef GetStock();

    /// Mastercam's Shared folder (APP_DIR_SHARED).
    std::wstring SharedDir();

    /// The part's units.
    bool PartIsMetric();

    /// Deletes an operation (any kind) with Mastercam's operation manager. False when there is no such operation.
    bool DeleteOperation(int id);

    // ------------------------------------------------------------------ creating operations
    /// What every lathe operation takes from the caller. Zero (or an empty name) keeps Mastercam's default, which
    /// for speeds and feed is the tool's. coolant: 0 = default, 1 = off, 2 = flood, 3 = mist, 4 = through the tool.
    struct OpCommon
    {
        int toolNumber = 0;
        std::wstring name;
        double css = 0;          ///< surface speed (CSS); css and rpm are exclusive
        double rpm = 0;
        double maxRpm = 0;
        double feedPerRev = 0;
        int coolant = 0;
    };

    /// Adds an operation of this type (a TP_L* op code) at the end of the active lathe machine group, on Mastercam's
    /// defaults: the part's lathe tool toolNumber, the lathe planes (tool plane XZ upper left, construction plane
    /// and WCS "Lathe Z = World Z"), then the caller's values. Returns its id. It is marked dirty, not regenerated.
    /// NotLathe without an active lathe group, ToolFailed when the part has no such lathe tool.
    int CreateOperation(int opCode, const OpCommon& c);

    /// Stores points on an operation as toolpath points, from flat [radius1, z1, radius2, z2, ...] (lathe X is a
    /// radius here, in part units). GeometryFailed when Mastercam does not store them.
    void SetPoints(int opId, const std::vector<double>& radiusZ);

    /// Face parameters. NaN keeps Mastercam's default.
    struct FaceParams
    {
        double roughStep;
        double finishStock;
    };
    void SetFaceParams(int opId, const FaceParams& p);

    /// The two ends of a chain, as lathe (radius, z).
    struct ChainEnds
    {
        double r0 = 0, z0 = 0, r1 = 0, z1 = 0;
    };

    /// Checks that the entities (by id) are curves in the lathe plane (world XZ, Y = 0) that make one open chain,
    /// and returns its ends. GeometryFailed naming the ids that are missing, not curves, or off the plane, or saying
    /// how many chains they make.
    ChainEnds CheckChain(const std::vector<int>& ids);

    /// Chains the entities (as CheckChain) onto the operation as its drive chain, starting at the end nearest
    /// (startRadius, startZ).
    void AttachChain(int opId, const std::vector<int>& ids, double startRadius, double startZ);

    /// Rough and finish parameters. NaN (or 0 for the ints) keeps Mastercam's default.
    /// side: 1 = OD, 2 = ID. comp: 1 = computer, 2 = control, 3 = wear.
    struct RoughParams
    {
        int side;
        double depthOfCut;
        double stockX;
        double stockZ;
    };
    void SetRoughParams(int opId, const RoughParams& p);

    struct FinishParams
    {
        int side;
        int passes;
        double stockX;
        double stockZ;
        int comp;
    };
    void SetFinishParams(int opId, const FinishParams& p);

    // Groove (TP_LPLUNGE_ROUGH, chain shape). side: 0 = default, 1 = OD, 2 = ID, 3 = face. finish: -1 default, 0 off, 1 on.
    // NaN = default. stockX/stockZ go to the last pass that runs: the finish when it is on, else the rough (0 by default).
    struct GrooveParams
    {
        int side;
        double roughStep;
        int finish;
        double stockX;
        double stockZ;
    };
    void SetGrooveParams(int opId, const GrooveParams& p);

    // Drill (TP_LDRILL). depth: absolute Z; depthAtTip 1 = the tip, 0 = full diameter (Mastercam adds the point).
    // cycle: 0 = default, 1 = drill, 2 = peck, 3 = chip break, 4 = tap. NaN = default.
    struct DrillParams
    {
        double startZ;
        double depth;
        int depthAtTip;
        int cycle;
        double peck;
        double dwell;
    };
    void SetDrillParams(int opId, const DrillParams& p);

    struct RegenResult
    {
        bool ok = false;
        int nciMoves = 0;           ///< motion lines in the operation's NCI (rapid, feed and arc moves)
        std::vector<int> earlier;   ///< dirty operations of the same group before it, regenerated first
    };

    /// Regenerates the dirty operations before it in its machine group (lathe ops cut the stock those leave), then
    /// the operation. ok is false when it is still dirty afterwards.
    RegenResult Regenerate(int opId);
}
