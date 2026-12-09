"""The discovery job runs the steps that exist for .NET only for a .NET repository, and nothing else is conditional:
a React repository skips them (`when: context tech_stack eq dotnet`), a .NET repository runs every step as before."""
import unittest
from pathlib import Path

import yaml

from app.workflow.definition.model import JobDefinitionFile, StepNode
from app.workflow.runtime.when_eval import evaluate_when

JOB = Path(__file__).resolve().parents[1] / "app" / "jobs" / "phase0-repository-discovery.yaml"

# test-coverage-assessment runs for React since v22 (its npm hook, --hook tests).
DOTNET_ONLY = {"entry-point-inventory"}


def steps() -> dict[str, StepNode]:
    definition = JobDefinitionFile.model_validate(yaml.safe_load(JOB.read_text(encoding="utf-8")))
    return {node.step: node for node in definition.flow if isinstance(node, StepNode)}


class DiscoveryJobByTechStack(unittest.TestCase):
    def runs(self, step: str, tech_stack: str) -> bool:
        node = steps()[step]
        return node.when is None or evaluate_when(node.when, params={}, job_context={"tech_stack": tech_stack}, step_statuses={})

    def test_only_the_dotnet_only_steps_are_conditional(self):
        self.assertEqual({name for name, node in steps().items() if node.when is not None}, DOTNET_ONLY)

    def test_a_dotnet_repository_runs_every_step(self):
        self.assertTrue(all(self.runs(name, "dotnet") for name in steps()))

    def test_a_react_repository_skips_exactly_the_dotnet_only_steps(self):
        self.assertEqual({name for name in steps() if not self.runs(name, "npm")}, DOTNET_ONLY)

    def test_the_steps_with_a_tech_stack_behind_them_run_for_react(self):
        for name in ("solution-discovery", "application-fingerprinting", "dependency-assessment", "dependency-hierarchy",
                     "outbound-invocation-inventory", "item-detection", "test-coverage-assessment", "impact-analysis",
                     "conversion-preparation"):
            self.assertTrue(self.runs(name, "npm"), name)


if __name__ == "__main__":
    unittest.main()
