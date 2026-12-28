from uuid import uuid4
from datetime import UTC, datetime
from recruiter_ai.domain.models.ideal_candidates import IdealCandidate, CandidateCharacteristic
from recruiter_ai.domain.models.hiring import Requirement, EvaluationMethod
from recruiter_ai.domain.enums import RequirementImportance, RequirementType, RequirementSource, ConfirmationState

class EvaluationCompiler:
    @staticmethod
    def compile(
        ideal_candidate: IdealCandidate,
        characteristics: list[CandidateCharacteristic],
        organization_id,
        new_version: int,
    ) -> tuple[EvaluationMethod, list[Requirement]]:
        
        # 1. Create the EvaluationMethod state wrapper
        evaluation_method = EvaluationMethod(
            id=uuid4(),
            organization_id=organization_id,
            hiring_goal_id=ideal_candidate.hiring_goal_id,
            version=new_version,
            compiled_from_ideal_candidate_id=ideal_candidate.id,
            compiled_from_ideal_candidate_version=ideal_candidate.version,
            status="ready",
            compilation_attempt=1
        )
        
        # 2. Compile Requirements from Characteristics
        requirements = []
        for char in characteristics:
            # Deterministic translation
            # Unknown policy defaults to Unknown
            # Adjacent policy defaults to strict (not equivalent)
            
            imp_map = {
                "must_have": RequirementImportance.MUST_HAVE.value,
                "preferred": RequirementImportance.PREFERRED.value,
                "nice_to_have": RequirementImportance.NICE_TO_HAVE.value,
            }
            importance = imp_map.get(char.importance, RequirementImportance.PREFERRED.value)
            
            req = Requirement(
                id=uuid4(),
                stable_id=uuid4(), # Could link to char.stable_id if we want 1:1 stable ID mapping, but let's generate a new one or use char.stable_id. We'll use char.stable_id.
                organization_id=organization_id,
                hiring_goal_id=ideal_candidate.hiring_goal_id,
                version=new_version,
                name=char.name,
                description=char.description,
                importance=importance,
                type=RequirementType.OTHER.value,
                evidence_needed=f"Evidence demonstrating: {char.name}. Context: {char.why_it_matters or 'N/A'}",
                unknown_policy="Insufficient evidence = Unknown",
                adjacent_policy="Related experience does not automatically satisfy the requirement.",
                source=RequirementSource.CONFIRMED.value,
                confirmation_state=ConfirmationState.CONFIRMED.value,
                compiled_from_ideal_candidate_id=ideal_candidate.id,
                compiled_from_ideal_candidate_version=ideal_candidate.version,
                compiled_from_characteristic_stable_id=char.stable_id,
                created_at=datetime.now(UTC)
            )
            req.stable_id = char.stable_id
            requirements.append(req)
            
        return evaluation_method, requirements
