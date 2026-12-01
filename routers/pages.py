from fastapi import APIRouter, Cookie, HTTPException, Query, Request, Depends, File, Form, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from services.attraction_service import get_attractions
from services.profile_service import get_authenticated_context
from core.config import MAPBOX_ACCESS_TOKEN
from services.unsplash_service import get_random_unsplash_photos
from core.security import get_access_token, get_current_user_id
from services.profile_service import update_profile_row, upload_avatar

router = APIRouter()
templates = Jinja2Templates(directory="templates")

@router.get("/")
def home(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if context is None:
        context = {
            "is_guest": True,
            "user_name": "Guest",
            "user_initials": "",
            "user_avatar_url": None,
        }
    return templates.TemplateResponse(request, "index.html", context)

@router.get("/overview", response_class=HTMLResponse)
async def get_overview(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    
    if not context:
        return RedirectResponse(url="/login", status_code=303)

    context.update({
        "recent_trips": [],
        "wishlist": [],
    })
    return templates.TemplateResponse(
        request=request,
        name="overview.html",
        context=context,
    )

@router.get("/trips", response_class=HTMLResponse)
async def profile_trips(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if not context:
        return RedirectResponse(url="/login", status_code=303)

    attractions_list = get_attractions()

    context.update({
        "attractions": attractions_list,
        "mapbox_token": MAPBOX_ACCESS_TOKEN,
    })
    return templates.TemplateResponse(
        request=request,
        name="trips.html",
        context=context,
    )

@router.get("/profile", response_class=HTMLResponse)
async def get_profile(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if context:
        return templates.TemplateResponse(
            request=request,
            name="profile.html",
            context=context,
        )

    return RedirectResponse(url="/login", status_code=303)

@router.post("/api/user/avatar")
@router.post("/api/user/avatar/upload")
async def api_upload_avatar(
    avatar: UploadFile = File(...),
    access_token: str = Depends(get_access_token),
    user_id: str = Depends(get_current_user_id),
):
    public_url = await upload_avatar(avatar, access_token, user_id)
    return Response(
        content=f'<img src="{public_url}" alt="Avatar" class="w-full h-full object-cover">',
        media_type="text/html",
    )

@router.get("/expenses", response_class=HTMLResponse)
async def get_expenses(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if not context:
        return RedirectResponse(url="/login", status_code=303)

    return templates.TemplateResponse(
        request=request,
        name="expenses.html",
        context=context,
    )

@router.get("/expensesexp", response_class=HTMLResponse)
async def get_expenses(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if not context:
        return RedirectResponse(url="/login", status_code=303)

    return templates.TemplateResponse(
        request=request,
        name="expenses(EXP).html",
        context=context,
    )

@router.get("/profile settings", response_class=HTMLResponse)
async def get_profile_settings(
    request: Request,
    sb_access_token: str | None = Cookie(default=None, alias="sb-access-token"),
):
    context = get_authenticated_context(sb_access_token)
    if not context:
        return RedirectResponse(url="/login", status_code=303)

    return templates.TemplateResponse(
        request=request,
        name="profile_settings.html",
        context=context,
    )
