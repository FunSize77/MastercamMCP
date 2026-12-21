// Helpers shared by the native files (SDK types: include after pch.h). Not seen by the managed facade.
#pragma once

namespace mcl
{
    /// The live operation with this id in the main operation list, or nullptr.
    operation* FindOp(int id);

    /// Runs one operation_manager mode on a copy of the live operation (the manager may rewrite what it gets).
    bool OpManager(operation* op, short mode);

    /// The active machine group; NotLathe unless it is a lathe group.
    op_group* ActiveLatheGroup();
}

namespace mcl
{
    struct OpCommon;
    /// Applies the caller's tool, speed, feed, coolant and name to a live operation (no rewrite).
    void ApplyCommon(operation& op, const OpCommon& c);
}
