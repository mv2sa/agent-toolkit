from ..core.validation import require_id
def validate_names(dependencies):
    for name, deps in dependencies.items():
        require_id(name, "job")
        for dep in deps:
            require_id(dep, "dependency")
