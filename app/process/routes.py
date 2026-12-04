from fastapi import FastAPI, status, HTTPException, Depends, Request, Response, File, UploadFile
from typing import Literal
from fastapi.responses import JSONResponse
from scalar_fastapi import get_scalar_api_reference
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from jose import JWTError,jwt
from datetime import datetime,timedelta
from models.schemas import Users,UserAuthentication,UpdateUser,RecoveryPassword,ResetPassword,Account,PointsOfInterest,RoutesCreation,Drivers,UpdateDriver,CreateTrip,ProtocolProfileCreate,StartTrip,UpdatePoint,UpdateRoute,UpdateTrip,UpdateProtocolProfile
from control.configuration import Config
from process.user_process import UserProcess
from process.account_process import AccountProcess
from process.routes_process import RoutesProcess
from process.vehicles_process import VehichlesProcess
from process.driver_process import DriverProcess
from process.profiles import ProfilesProcess
from process.monitoring_process import MonitoringProcess
from starlette.middleware.base import BaseHTTPMiddleware
from process.s3_process import S3Process, PhotoNotFoundError, InvalidImageError, PhotoTooLargeError
import secrets



app = FastAPI()
user_process = UserProcess()
account_process = AccountProcess()
routes_process = RoutesProcess()
vehicle_process = VehichlesProcess()
driver_process = DriverProcess()
protocol_profile_process = ProfilesProcess()
monitoring_process = MonitoringProcess()
s3_process = S3Process(bucket="bucket-403790")


IMAGE_FIELDS = {
    "photo_id":         ("photo_url",         "photo"),
    "license_front_id": ("license_front_url", "license"),
    "license_back_id":  ("license_back_url",  "license"),
}

REMOVE_FLAGS = {
    "photo_url":         "remove_photo",
    "license_front_url": "remove_license_front",
    "license_back_url":  "remove_license_back",
}


async def cleanup_keys(account_uuid, keys):
    for key in keys:
        if key:
            await s3_process.safe_delete(account_uuid, key)


async def finalize_images(account_uuid, body) -> dict:
    ids = [getattr(body, f) for f in IMAGE_FIELDS if getattr(body, f, None)]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, detail={"message": "Each image must be uploaded separately"})

    result = {}
    try:
        for id_field, (column, kind) in IMAGE_FIELDS.items():
            image_id = getattr(body, id_field, None)
            if image_id:
                result[column] = await s3_process.finalize_photo(account_uuid, image_id, kind=kind)
    except PhotoNotFoundError:
        await cleanup_keys(account_uuid, result.values())
        raise HTTPException(400, detail={"message": "Image not found or expired"})
    except InvalidImageError:
        await cleanup_keys(account_uuid, result.values())
        raise HTTPException(400, detail={"message": "Invalid image"})
    return result


origins = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:5175"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE","PATCH"], 
    allow_headers=["Authorization", "Content-Type"],
)
security = HTTPBearer()


class TenantMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):

        excluded_paths = [
            "/auth/account/user",
            "/auth/verify/account",
            "/account",
            "/accounts",
            "/scalar",
            "/docs",
            "/openapi.json"
        ]
        if request.url.path in excluded_paths:
            return await call_next(request)
        
        host = request.headers.get("host") 
        slug = host.split(".")[0]     
        slug = "pslog"      
        print("Slug:",slug)
        
        account = await user_process.get_account_from_slug(slug)
        
        if not account:
            return JSONResponse( 
                status_code=404, 
                content={"message": "Account not found"}
            )
        
        request.state.account = account
        
        response = await call_next(request)
        return response

app.add_middleware(TenantMiddleware)


def create_token(data: dict):
    payload = data.copy()
    payload["exp"] = datetime.utcnow() + timedelta(minutes=Config.TOKEN_EXPIRE_MINUTES)
    return jwt.encode(payload, Config.SECRET_KEY, algorithm="HS256")


@app.get("/auth/verify", status_code=status.HTTP_200_OK)
def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        return {"valid": True, "user": payload.get("sub")}
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid token or expired"}
        )
    
@app.post("/auth/user",status_code=status.HTTP_200_OK)
async def authenticate_user(body: UserAuthentication,request:Request):
    account = request.state.account
    account_uuid= account[0][0]
    user = body.model_dump()
    user_validation = await user_process.authenticate_user(user,account_uuid)
    if not user_validation :
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail={"message":"unauthorized access"})
    
    token = create_token({"sub": user["username"],"user_id":user_validation["id"],"role":user_validation["role"]})
    await user_process.save_last_access(user_validation["id"],account_uuid)

    return {"token": token}


@app.get("/auth/verify/account", status_code=status.HTTP_200_OK)
def verify_token_account(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        return {"valid": True, "user": payload.get("sub")}
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid token or expired"}
        )


@app.post("/auth/account/user",status_code=status.HTTP_200_OK)
async def authenticate_user_account_request(body: UserAuthentication):
    user = body.model_dump()
    user_validation = await account_process.authenticate_user_account(user)
    if not user_validation :
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,detail={"message":"unauthorized access"})
    
    token = create_token({"sub": user["username"],"user_id":user_validation["id"]})
    return {"token": token}




@app.post("/auth/recovery", status_code=status.HTTP_200_OK)
async def recovery_password(body: RecoveryPassword, request: Request):
    account = request.state.account
    account_uuid = account[0][0]
    
    user = await user_process.get_user_by_email(body.email,account_uuid)
    
    if not user:
        return {"message": "If the correo exists, you will receive an email"}
    
    token = secrets.token_urlsafe(32)
    await user_process.save_recovery_token(user["id"], token)

    await user_process.send_recovery_email(body.email,token,"local")
    
    return {"message": "If the correo exists, you will receive an email"}


@app.post("/auth/reset", status_code=status.HTTP_200_OK)
async def reset_password(body: ResetPassword,request:Request):
    token_data = await user_process.get_recovery_token(body.token)
    account = request.state.account
    account_uuid= account[0][0]    
    if not token_data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                          detail={"message": "Invalid token or expired"})
    
    await user_process.update_password_process(token_data["user_id"], body.new_password,account_uuid,body.token)
  
    return {"message": "Password successfully reset"}



@app.post("/users",status_code=status.HTTP_201_CREATED)
async def create_user(body:Users,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    user = body.model_dump()    
    account = request.state.account
    account_uuid= account[0][0]
    user_response= await user_process.create_user(account_uuid,user)
    if user_response =="DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"user already created"})
    if not user_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error creating user"})
    return {"message":"User created successfully"}

@app.get("/users",status_code=status.HTTP_200_OK)
async def get_users(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    users = await user_process.get_users(account_uuid)
    if not users:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":users}

@app.patch("/users/{username}",status_code=status.HTTP_200_OK)
async def patch_user(username:str,body:UpdateUser, request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account = request.state.account
    account_uuid = account[0][0]
    update_data = body.model_dump(exclude_none=True)
    if not update_data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                          detail={"message": "No fields to update"})
    update_response = await user_process.update_user_by_id(account_uuid,update_data,username)
    if not update_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":"User not found"})

    if update_response == "DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"user already created"})
    
    return {"message":"User updated successfully"}
    

@app.delete("/users/{username}",status_code=status.HTTP_200_OK)
async def delete_user(username:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    delete_result= await user_process.delete_user_from_table(account_uuid,username)
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"User {username} not found"})
    if delete_result == "FORBIDDEN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Admin can't be deleted"}
        )

    return {"message":f"User {username} deleted successfully"}

@app.post("/account", status_code=status.HTTP_201_CREATED)
async def create_account(body: Account, credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        user_id = payload.get("user_id")
        username = payload.get("sub")
        
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid token or expired"}
        )

    body_information = body.model_dump()
    validate_user = await account_process.validate_user_permission(user_id,username)
    if not validate_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Not enough permissions"}
        )
    
    create_account_response = await account_process.register_account(body_information)

    if create_account_response =="DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Account already created"})
    
    elif create_account_response == "Unauthorized":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,detail={"message":"invalid keys"})

    return {"message":"Account created successfully"}


@app.delete("/account/{slug_account}", status_code=status.HTTP_200_OK)
async def delete_account(slug_account, credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        user_id = payload.get("user_id")
        username = payload.get("sub")
        
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid token or expired"}
        )

    validate_user = await account_process.validate_user_permission(user_id,username)
    if not validate_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Not enough permissions"}
        )
    
    print("slug to delete: ",slug_account)
    delete_account_result = await account_process.delete_account_from_table(slug_account)  
    if not delete_account_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"Account {slug_account} not found"})

    return {"message":f"Account {slug_account} deleted successfully"}



@app.get("/accounts",status_code=status.HTTP_200_OK)
async def get_accounts(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        user_id = payload.get("user_id")
        username = payload.get("sub")
        
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid token or expired"}
        )

    validate_user = await account_process.validate_user_permission(user_id,username)
    if not validate_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Not enough permissions"}
        )
    accounts_response = await account_process.get_accounts_list()
    
    if not accounts_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    
    if accounts_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    
    return {"data": accounts_response}



@app.post("/points",status_code=status.HTTP_201_CREATED)
async def create_point(body:PointsOfInterest,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    point_information = body.model_dump()
    point_name = point_information["point_name"]
    account = request.state.account
    account_uuid= account[0][0]
    point_response= await routes_process.create_point(point_information,account_uuid,user_id)
    if not point_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error creating point"})
    
    if point_response =="DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":f"Point {point_name} already created"})
    return {"message":"Point created successfully"}



@app.get("/points",status_code=status.HTTP_200_OK)
async def get_points(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    points_response = await routes_process.get_points(account_uuid)

    if points_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not points_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":points_response}



@app.delete("/points/{point_id}",status_code=status.HTTP_200_OK)
async def delete_point(point_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    delete_result= await routes_process.remove_point(point_id,user_id,account_uuid)
    deletion_status = delete_result.get("deleted")
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"Point {point_id} not found"})

    if deletion_status == False:
        route_in_used = delete_result.get("route_name")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":f"Point in used by the route: {route_in_used}"})


    return {"message":f"Point {point_id} deleted successfully"}


@app.post("/routes",status_code=status.HTTP_201_CREATED)
async def create_route(body:RoutesCreation,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    route_body = body.model_dump()
    account = request.state.account
    account_uuid= account[0][0]
    route_name = route_body["route_name"]
    route_response= await routes_process.create_route(route_body,account_uuid,user_id)
    if not route_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error creating route"})

    if route_response =="DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":f"Route {route_name} already created"})
    return {"message":"Route created successfully"}


@app.get("/routes",status_code=status.HTTP_200_OK)
async def get_routes(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    vehicles_response = await routes_process.get_routes(account_uuid)

    if vehicles_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not vehicles_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":vehicles_response}


@app.get("/routes/waypoints/{route_id}",status_code=status.HTTP_200_OK)
async def get_routes(route_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    waypoints_response = await routes_process.get_waypoints_from_route(route_id)

    if waypoints_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not waypoints_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":waypoints_response}


@app.delete("/routes/{route_id}",status_code=status.HTTP_200_OK)
async def delete_route(route_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    delete_result= await routes_process.delete_route_from_table(account_uuid,route_id)
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"Route {route_id} not found"})


    return {"message":f"Route {route_id} deleted successfully"}


@app.get("/vehicles/{route_id}",status_code=status.HTTP_200_OK)
async def get_vehicles(route_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    vehicles_response = await vehicle_process.show_vehicles(account_uuid,route_id)

    if vehicles_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not vehicles_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":vehicles_response}



@app.get("/clients",status_code=status.HTTP_200_OK)
async def get_clients(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    clients_response = await user_process.get_clients_from_fulltrack(account_uuid)

    if clients_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not clients_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":clients_response}


@app.get("/clients-assinged",status_code=status.HTTP_200_OK)
async def get_clients_assigned(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    clients_response = await user_process.get_clients_assigned_from_fulltrack(account_uuid,user_id)

    if clients_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not clients_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":clients_response}


@app.post("/drivers", status_code=status.HTTP_201_CREATED)
async def create_driver(body: Drivers, request: Request,
                        credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    driver = body.model_dump(exclude=set(IMAGE_FIELDS))

    new_keys = await finalize_images(account_uuid, body)
    for column, _ in IMAGE_FIELDS.values():
        driver[column] = new_keys.get(column)

    try:
        driver_response = await driver_process.create_driver(driver, account_uuid)
    except Exception:
        await cleanup_keys(account_uuid, new_keys.values())
        raise

    if driver_response == "DUPLICATE" or not driver_response:
        await cleanup_keys(account_uuid, new_keys.values())
        if driver_response == "DUPLICATE":
            raise HTTPException(status.HTTP_409_CONFLICT, detail={"message": "Driver already created"})
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message": "Error creating driver"})

    return {"message": "Driver created successfully"}


@app.post("/drivers/photo", status_code=status.HTTP_200_OK)
async def upload_photo(request: Request,
                       file: UploadFile = File(...),
                       credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    data = await file.read(S3Process.MAX_SIZE + 1)
    try:
        photo_id = await s3_process.store_upload(account_uuid, data)
    except PhotoTooLargeError:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail={"message": "Image exceeds 5 MB"})
    return {"photo_id": photo_id}


@app.get("/drivers",status_code=status.HTTP_200_OK)
async def get_drivers(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    drivers_response = await driver_process.show_drivers(account_uuid)

    if drivers_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not drivers_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    
    for d in drivers_response:
        d["photo_url"] = s3_process.get_photo_url(d.get("photo_url"))
        d["license_front_url"] = s3_process.get_photo_url(d.get("license_front_url"), expires=300)
        d["license_back_url"] = s3_process.get_photo_url(d.get("license_back_url"), expires=300)
    return {"data":drivers_response}


@app.get("/drivers/{driver_id}/trips",status_code=status.HTTP_200_OK)
async def get_drivers_trips(driver_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    driver_trip_response = await driver_process.get_drivers_trips_information(driver_id,account_uuid)

    if driver_trip_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not driver_trip_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})


    return {"data":driver_trip_response}


@app.delete("/drivers/{driver_id}",status_code=status.HTTP_200_OK)
async def delete_driver(driver_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    old_keys = await driver_process.get_driver_photo_key(account_uuid, driver_id)
    delete_result = await driver_process.remove_driver(driver_id, user_id, account_uuid)
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message": f"Driver {driver_id} not found"})

    await cleanup_keys(account_uuid, (old_keys or {}).values())

    return {"message": f"Driver {driver_id} deleted successfully"}


@app.patch("/drivers/{driver_id}", status_code=status.HTTP_200_OK)
async def patch_driver(driver_id: str, body: UpdateDriver, request: Request,
                       credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    exclude = set(IMAGE_FIELDS) | set(REMOVE_FLAGS.values())
    update_data = body.model_dump(exclude_none=True, exclude=exclude)

    old_keys = await driver_process.get_driver_photo_key(account_uuid, driver_id) or {}

    new_keys = await finalize_images(account_uuid, body)
    update_data.update(new_keys)

    keys_to_delete = []
    for column, flag in REMOVE_FLAGS.items():
        if column in new_keys:                      
            keys_to_delete.append(old_keys.get(column))
        elif getattr(body, flag):                  
            update_data[column] = None
            keys_to_delete.append(old_keys.get(column))

    if not update_data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"message": "No fields to update"})

    try:
        update_response = await driver_process.update_driver(account_uuid, update_data, driver_id)
    except Exception:
        await cleanup_keys(account_uuid, new_keys.values())
        raise

    if not update_response or update_response == "DUPLICATE":
        await cleanup_keys(account_uuid, new_keys.values())
        if update_response == "DUPLICATE":
            raise HTTPException(status.HTTP_409_CONFLICT, detail={"message": "driver already created"})
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"message": "Driver not found"})

    await cleanup_keys(account_uuid, keys_to_delete)   # solo después de un UPDATE exitoso

    return {"message": "Driver updated successfully"}


@app.post("/trip-assigment",status_code=status.HTTP_201_CREATED)
async def create_trip(body:CreateTrip,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    trip_body = body.model_dump()
    account = request.state.account
    account_uuid= account[0][0]
    route_response= await routes_process.create_trip(account_uuid,user_id,trip_body)
    if not route_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error creating trip"})

    if route_response == "DRIVER_IN_ROUTE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"The driver is in route"})

    return {"message":"Trip created successfully"}


@app.get("/trip-assigment",status_code=status.HTTP_200_OK)
async def get_trips(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    vehicles_response = await routes_process.show_trips(account_uuid)

    if vehicles_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not vehicles_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":vehicles_response}



@app.delete("/trip-assigment/{trip_id}",status_code=status.HTTP_200_OK)
async def delete_trip(trip_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    delete_result= await routes_process.remove_trip(account_uuid,trip_id)
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"Trip {trip_id} not found"})


    return {"message":f"Trip {trip_id} deleted successfully"}



@app.post("/protocol-profile",status_code=status.HTTP_201_CREATED)
async def create_protocol_profile(body:ProtocolProfileCreate,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    profile_body = body.model_dump()
    account = request.state.account
    account_uuid= account[0][0]
    profile_response= await protocol_profile_process.protocol_profile_creation(account_uuid,user_id,profile_body)
    if not profile_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error creating profile"})

    return {"message":"Profile created successfully"}


@app.get("/protocol-profile",status_code=status.HTTP_200_OK)
async def get_trips(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    profile_response = await protocol_profile_process.show_protocols(account_uuid)

    if profile_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not profile_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":profile_response}


@app.delete("/protocol-profile/{protocol_id}",status_code=status.HTTP_200_OK)
async def delete_protocol_profile(protocol_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})
    
    account = request.state.account
    account_uuid = account[0][0]
    delete_result= await protocol_profile_process.delete_protocol_profile_from_table(account_uuid,protocol_id)
    if not delete_result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":f"Protocol {protocol_id} not found"})


    return {"message":f"Protocol {protocol_id} deleted successfully"}


@app.get("/monitoring",status_code=status.HTTP_200_OK)
async def get_monitoring_information(request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    monitoring_response = await monitoring_process.get_monitoring_information(account_uuid)

    if monitoring_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not monitoring_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    
    for d in monitoring_response:
        d["photo_url"] = s3_process.get_photo_url(d.get("photo_url"))
    return {"data":monitoring_response}



@app.get("/monitoring/{trip_id}/stops",status_code=status.HTTP_200_OK)
async def get_monitoring_information(trip_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account = request.state.account
    account_uuid = account[0][0]
    monitoring_response = await monitoring_process.get_stops_information(trip_id)

    if monitoring_response == "NO_CONTENT":
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if not monitoring_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"message":f"Server error"})
    return {"data":monitoring_response}


@app.patch("/trip-assigment/{trip_id}/status",status_code=status.HTTP_200_OK)
async def start_trip(trip_id:str,body: StartTrip ,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
        user_id = payload.get("user_id")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account = request.state.account
    account_uuid = account[0][0]
    trip_status = body.trip_status
    update_response = await monitoring_process.modify_trip_status(account_uuid,trip_id,trip_status)
    if not update_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"message":"Trip not found"})
    return {"message":"Trip updated successfully"}



@app.patch("/points/{point_id}",status_code=status.HTTP_200_OK)
async def update_point(point_id:str,body:UpdatePoint,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    point_information = body.model_dump(exclude_none=True)
    if not point_information:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,detail={"message":"No fields to update"})
    update_response = await routes_process.update_point(account_uuid,point_information,point_id)
    if update_response == "DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Point name already exists"})
    if not update_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Point {point_id} not found"})
    return {"message":"Point updated successfully"}


@app.get("/routes/{route_id}",status_code=status.HTTP_200_OK)
async def get_route_detail(route_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account_uuid = request.state.account[0][0]
    route_response = await routes_process.get_route_detail(account_uuid,route_id)
    if route_response is False:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Server error"})
    if not route_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Route {route_id} not found"})
    return {"data":route_response}


@app.put("/routes/{route_id}",status_code=status.HTTP_200_OK)
async def update_route(route_id:str,body:UpdateRoute,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    route_information = body.model_dump()
    update_response = await routes_process.update_route(account_uuid,route_id,route_information)
    if update_response == "NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Route {route_id} not found"})
    if update_response == "POINT_NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,detail={"message":"Point not found"})
    if update_response == "ROUTE_IN_USE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Route has scheduled or in progress trips"})
    if update_response == "DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":f"Route {route_information['route_name']} already created"})
    if not update_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error updating route"})
    return {"message":"Route updated successfully"}


@app.get("/trip-assigment/{trip_id}",status_code=status.HTTP_200_OK)
async def get_trip_detail(trip_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account_uuid = request.state.account[0][0]
    trip_response = await routes_process.get_trip_detail(account_uuid,trip_id)
    if trip_response is False:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Server error"})
    if not trip_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Trip {trip_id} not found"})
    return {"data":trip_response}


@app.put("/trip-assigment/{trip_id}",status_code=status.HTTP_200_OK)
async def update_trip(trip_id:str,body:UpdateTrip,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    trip_information = body.model_dump()
    update_response = await routes_process.update_trip(account_uuid,trip_id,trip_information)
    if update_response == "NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Trip {trip_id} not found"})
    if update_response == "NOT_EDITABLE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Only scheduled trips can be edited"})
    if update_response == "DRIVER_IN_ROUTE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"The driver is in route"})
    if update_response == "DRIVER_NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,detail={"message":"Driver not found"})
    if update_response == "DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Folio already exists"})
    if not update_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error updating trip"})
    return {"message":"Trip updated successfully"}


@app.get("/protocol-profile/{protocol_id}",status_code=status.HTTP_200_OK)
async def get_protocol_profile_detail(protocol_id:str,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    account_uuid = request.state.account[0][0]
    profile_response = await protocol_profile_process.get_protocol_detail(account_uuid,protocol_id)
    if profile_response is False:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Server error"})
    if not profile_response:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Protocol {protocol_id} not found"})
    return {"data":profile_response}


@app.put("/protocol-profile/{protocol_id}",status_code=status.HTTP_200_OK)
async def update_protocol_profile(protocol_id:str,body:UpdateProtocolProfile,request:Request,credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, Config.SECRET_KEY, algorithms=["HS256"])
        role = payload.get("role")
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                          detail={"message": "Not enough permissions"})

    account_uuid = request.state.account[0][0]
    profile_body = body.model_dump()
    update_response = await protocol_profile_process.update_protocol_profile(account_uuid,protocol_id,profile_body)
    if update_response == "NOT_FOUND":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,detail={"message":f"Protocol {protocol_id} not found"})
    if update_response == "LOCKED_RULE":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,detail={"message":"Locked rules cannot be disabled"})
    if update_response == "DUPLICATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,detail={"message":"Protocol name already exists"})
    if not update_response:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,detail={"message":"Error updating profile"})
    return {"message":"Profile updated successfully"}



@app.get("/scalar",include_in_schema=False)
def get_scalar_docs():
    return get_scalar_api_reference(openapi_url=app.openapi_url,title="Documentation")
