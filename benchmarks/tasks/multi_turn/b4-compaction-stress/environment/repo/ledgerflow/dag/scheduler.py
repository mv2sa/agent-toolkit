"""Dependency-first execution of named jobs."""
class DagScheduler:
    def __init__(self, dependencies):
        self.dependencies = {node: tuple(deps) for node, deps in dependencies.items()}
    def run(self, execute):
        results = []
        def visit(node, path):
            if node in path:
                return
            for dependency in self.dependencies.get(node, ()):
                visit(dependency, path | {node})
            results.append(execute(node))
        depended_on = {d for deps in self.dependencies.values() for d in deps}
        for node in self.dependencies:
            if node not in depended_on:
                visit(node, set())
        return results
