from fastapi import APIRouter
from domain import box_routes, observation_routes

router = APIRouter()
router.include_router(observation_routes.router)
router.include_router(box_routes.router)
