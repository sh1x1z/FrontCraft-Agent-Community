"""Single offline source for the current 1.0 release gates."""


CANDIDATE_RELEASE_STATUS = {
    "providerHardCapVerified": False,
    "realCallApproved": False,
    "realModelCalls": 0,
    "realModelEvaluated": False,
    "formalReleaseApproved": False,
    "go": False,
}


def validate_release_status(status: object) -> bool:
    """This offline build cannot promote any live or publication gate."""
    return (
        isinstance(status, dict)
        and set(status) == set(CANDIDATE_RELEASE_STATUS)
        and all(type(value) is type(CANDIDATE_RELEASE_STATUS[key])
                and value == CANDIDATE_RELEASE_STATUS[key]
                for key, value in status.items())
    )
