def nodes(dependencies):
    return set(dependencies) | {d for deps in dependencies.values() for d in deps}
