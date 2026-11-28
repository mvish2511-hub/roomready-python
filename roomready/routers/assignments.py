from fastapi import APIRouter

from ..errors import (
    AlreadyAssigned,
    NoSuchAssignment,
    NoSuchHousekeeper,
    NoSuchRoom,
    StepSkipped,
)
from ..handlers import VALIDATION_RESPONSE, responses
from ..schemas import AssignIn, AssignOut, FinishOut, StartOut
from ..services import assignments
from ..services.rooms import get_property
from ..services.seed import PROPERTY
from . import ClockDep, SessionDep, SettingsDep

router = APIRouter(prefix="/assignments", tags=["assignments"])


@router.post(
    "",
    response_model=AssignOut,
    status_code=201,
    summary="Assign a dirty room to a housekeeper",
    responses={
        **responses(
            (AlreadyAssigned, "Room 214 is already assigned"),
            (NoSuchRoom, "There is no room '999' at harbour-view"),
            (NoSuchHousekeeper, "There is no housekeeper 'HK99' at harbour-view"),
            (StepSkipped, "Room 214 is occupied; it needs checkout first"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def assign(
    body: AssignIn,
    session: SessionDep,
    clock: ClockDep,
) -> AssignOut:
    # Use PROPERTY[0] because get_property expects the slug string.
    prop = get_property(session, PROPERTY[0])

    assignment, housekeeper = assignments.assign(
        session,
        prop,
        body.room,
        body.housekeeper,
        clock,
    )

    return AssignOut(
        assignment_id=assignments.public(assignment),
        room=body.room,
        assigned_to=housekeeper.name,
        assigned_at=assignment.assigned_at,
    )


@router.post(
    "/{assignment_id}/start",
    response_model=StartOut,
    summary="Start cleaning an assigned room",
    responses={
        **responses(
            (NoSuchAssignment, "Assignment does not exist"),
            (StepSkipped, "Room is not assigned"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def start(
    assignment_id: str,
    session: SessionDep,
    clock: ClockDep,
) -> StartOut:
    prop = get_property(session, PROPERTY[0])

    assignment = assignments.start(
        session,
        prop,
        assignment_id,
        clock,
    )

    return StartOut(
        assignment_id=assignments.public(assignment),
        started_at=assignment.started_at,
        state="cleaning",
    )


@router.post(
    "/{assignment_id}/finish",
    response_model=FinishOut,
    summary="Finish cleaning a room",
    responses={
        **responses(
            (NoSuchAssignment, "Assignment does not exist"),
            (StepSkipped, "Room is not being cleaned"),
        ),
        **VALIDATION_RESPONSE,
    },
)
def finish(
    assignment_id: str,
    session: SessionDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> FinishOut:
    prop = get_property(session, PROPERTY[0])

    assignment = assignments.finish(
        session,
        prop,
        assignment_id,
        clock,
        settings,
    )

    return FinishOut(
        assignment_id=assignments.public(assignment),
        finished_at=assignment.finished_at,
        clean_minutes=assignment.clean_minutes,
    )
