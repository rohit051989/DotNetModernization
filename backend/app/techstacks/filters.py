"""Keeping the .NET code to .NET projects.

`projects` holds the projects of every tech stack. Everything written for .NET (the planner, the scope, the structure
view, item detection, the estate map, the toolchain check) enumerates a repository's projects and assumes MSBuild, so
it asks only for the .NET ones: `tech_stack_id` NULL (a legacy row) or 'dotnet'. A stack's own code asks for its own.

Only enumerations of a repository's projects need this. A query that starts from a child row (a package, an
occurrence, an entry point) and joins to its project already has only the .NET projects, because the .NET steps never
produce a child row for another stack's project. `tests/test_techstack_readers.py` fails if a new enumeration of
`projects` is added without the filter.
"""

DOTNET_CONDITION = "(tech_stack_id IS NULL OR tech_stack_id = 'dotnet')"


def on_enabled_stacks(tech_stacks: list[str] | None) -> bool:
    """Whether something recorded with these tech stacks is shown while only the stacks in ENABLED_TECH_STACKS are on.
    No recorded stacks is a legacy one, which is .NET and always on. Something of several stacks is shown while any one
    is on. A repository of a stack that is switched off is hidden, not deleted: switch the stack on and it is back."""
    from app.techstacks import registry as stack_registry
    if not tech_stacks:
        return True
    return bool(set(tech_stacks) & (set(stack_registry.registry().ids()) | {"dotnet"}))


def dotnet_sql(alias: str | None = None) -> str:
    """The condition as SQL, for the table `projects`, or for `alias` when the query names one."""
    if alias is None:
        return DOTNET_CONDITION
    return f"({alias}.tech_stack_id IS NULL OR {alias}.tech_stack_id = 'dotnet')"


def dotnet_only(query):
    """A SQLAlchemy query over models.Project, limited to the .NET projects."""
    from app import models
    return query.filter((models.Project.tech_stack_id.is_(None)) | (models.Project.tech_stack_id == "dotnet"))
