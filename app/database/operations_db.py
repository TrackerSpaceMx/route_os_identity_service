from database.mysql_operations import MysqlOperations
from database.rabbit_operations import RabbitOperations
import bcrypt
from datetime import timedelta
import json
import uuid

class OperationsDB:
    def __init__(self):
        self.__mysqlOperations = MysqlOperations()
        self._rabbitOperations = RabbitOperations()

    @staticmethod
    def mexico_to_utc(dt):
        if dt is None:
            return None
        return dt - timedelta(hours=6)  

    def validate_password(self, password_input,password_hash):
        password_input_encoded = password_input.encode("utf-8")
        password_hash_encoded = password_hash.encode("utf-8")
        if bcrypt.checkpw(password_input_encoded,password_hash_encoded):
            return True
        else:
            return False

    async def get_account(self,slug:str):
        return await self.__mysqlOperations.select_accounts(slug)

    async def insert_user_in_table(self, account_id,user_information,password_hash,is_owner=0):
        uuid_account= account_id
        if not uuid_account:
            return False
        return await self.__mysqlOperations.insert_user(user_information,uuid_account,password_hash,is_owner)
        

    async def validate_user_from_table(self,user_information,slug):
        result= False
        username = user_information.get("username",None)
        password_input = user_information.get("password",None)
        if username:
            user_information_db = await self.__mysqlOperations.select_user(username,slug)
            if user_information and len(user_information_db)>0:
                username_db= user_information_db[0][0]
                password_hash =  user_information_db[0][1]
                password_validation = self.validate_password(password_input,password_hash)
                user_id = user_information_db[0][2]
                role = user_information_db[0][3]
                if password_validation:
                    result_dictionary = {"user":username_db,"id":user_id,"role": role}
                    result = result_dictionary
        return result
    

    async def validate_user_from_table_account(self,user_information):
        result= False
        username = user_information.get("username",None)
        password_input = user_information.get("password",None)
        if username:
            user_information_db = await self.__mysqlOperations.select_user_account(username)
            if user_information and len(user_information_db)>0:
                
                username_db= user_information_db[0][0]
                password_hash =  user_information_db[0][1]
                password_validation = self.validate_password(password_input,password_hash)
                user_id = user_information_db[0][2]
                if password_validation:
                    result_dictionary = {"user":username_db,"id":user_id}
                    result = result_dictionary
        return result
        
    
    async def update_user(self,account: str, body:dict,user_to_update:str):
        result = False
        update_result = await self.__mysqlOperations.update_user(account, body,user_to_update)
        if update_result:
            result = update_result
        return result
    

    async def delete_user_from_database(self, account:str, username:str):
        owner_validation = await self.__mysqlOperations.select_owner_status(username,account)
        if owner_validation:
            owner_status= owner_validation[0][0]
            if owner_status ==1:
                return "FORBIDDEN"
            return await self.__mysqlOperations.delete_user(account,username)
        return False

    async def query_user_by_email(self, email,account_id):
        user_response = await self.__mysqlOperations.select_user_email(email,account_id)
        if user_response and len(user_response)>0:
            return user_response
        return False
    
    async def save_token_to_reset_password(self,user_id,token,purpose):
        return await self.__mysqlOperations.insert_token(user_id,token,purpose)


    async def get_token_data(self,token):
        token_data= await self.__mysqlOperations.select_token(token)
        if token_data:
            user_id = token_data[1]
            return {"user_id":user_id}
        return False

    async def update_new_password_and_set_token_as_used(self,user_id:str,new_password:str,account:str,token:str):
        update_password_response = await self.__mysqlOperations.update_password(user_id,new_password,account)
        if update_password_response:
            print("Password updated")
            token_status= await self.__mysqlOperations.token_status(token)
            if token_status:
                return True
        return False


    async def select_account_user_by_id_and_username(self, user_id,username):
        user_response = await self.__mysqlOperations.select_user_account_with_id(username,user_id)
        return user_response
    
    async def register_account_in_table(self,account):
        account_result = await self.__mysqlOperations.insert_account(account)
        return account_result


    async def delete_account_from_table_with_users(self,slug_account):
        delete_response = await self.__mysqlOperations.delete_account(slug_account)
        return delete_response
    

    async def get_accounts_from_table(self):
        accounts_response = await self.__mysqlOperations.select_all_accounts()
        if accounts_response is None:
            return "NO_CONTENT"
        if accounts_response:
            accounts = []
            for account in accounts_response:
                account_dictionary = {"id":account[0],"slug":account[1],"name":account[2],"company":account[3],"rfc":account[4],"created_at":account[5]}
                accounts.append(account_dictionary)
            return accounts
        else:
            return False
    
    async def get_account_by_id(self,display_id):
        account_information = await self.__mysqlOperations.select_account_by_id(display_id)
        account_id = account_information[0][0]
        return account_id

    
    async def get_users_from_account(self,account_id):
        users_response = await self.__mysqlOperations.select_users(account_id)
        users =[]
        if users_response:
            for user in users_response:
                is_owner = user[8]
                print
                users_information= {"username":user[0],"role":user[1],"created_at":user[2],"email":user[3],"status":user[4],"phone":user[5],"recovery_email":user[6],"last_login_at":user[7],"name":user[9],"user_id":user[10]}
                if is_owner == 1:
                    users_information.update({"clientes_information":"all"})
                else:
                    clients_information = json.loads(user[11])
                    users_information.update({"clientes_information":clients_information})
                users.append(users_information)
            if len(users)>0:
                return users
        return False
    

    async def register_point_in_table(self,point_information,account_id,user_id):
        return await self.__mysqlOperations.insert_point(point_information,account_id,user_id)


    async def get_points_from_table(self,account_id):
        
        points_result = await self.__mysqlOperations.select_points(account_id) 
        points =[]
        if points_result:
            for point in points_result:
                point_information ={
                    "id":point[0],
                    "point_id":point[1],
                    "created_by":point[8],
                    "point_name":  point[3],
                    "category": point[4],
                    "coordinates": [point[5],point[6]],
                    "radius": point[9],
                    "created_at": point[7]
                }
                points.append(point_information)
            return points
        else:
            return "NO_CONTENT"

    async def remove_point_for_table(self,point_id,user_id,account_id):
        return await self.__mysqlOperations.delete_point(point_id,user_id,account_id)


    async def create_route_in_table(self,route_body,account_id,user_id):
        points = route_body.get("points",[])
        route_response = await self.__mysqlOperations.insert_route(route_body,account_id,user_id)
        waypoints_of_the_route=[]
        if route_response  == "DUPLICATE":
            return "DUPLICATE"

        elif route_response:
            route_id = await self.__mysqlOperations.select_route_by_display_id(route_response)
            if route_id and len(route_id)>0:
                route_id_mysql = route_id[0][0]
                for waypoint in points:
                    value_mysql =(route_id_mysql,waypoint["point_id"],waypoint["id"],waypoint["point_name"])
                    waypoints_of_the_route.append(value_mysql)
                
                waypoints_response = await self.__mysqlOperations.insert_waypoints(waypoints_of_the_route)
                return waypoints_of_the_route
            else:
                return False

        else:
            return False
        
    

    
    async def get_keys_from_table(self,account_id):
        keys_response = await self.__mysqlOperations.select_keys(account_id)
        if keys_response and len(keys_response)>0:
            api_key = keys_response[0][0]
            secret_key = keys_response[0][1]
            return api_key,secret_key
        else:
            return False,False
    

    async def insert_driver_in_table(self,driver_information,account_id):
        return await self.__mysqlOperations.insert_driver(driver_information,account_id)
    

    async def get_drivers_from_table(self,account_id):
        drivers_response = await self.__mysqlOperations.select_drivers(account_id)
        drivers=[]
        if drivers_response and len(drivers_response)>0:
            for driver in drivers_response:
                driver_structure= {"id":driver[0],"display_id":driver[1],"name":driver[2],"employee_number":driver[3],"phone":driver[4],"phone_secondary":driver[5],"photo_url":driver[6],"license_number" : driver[7], "license_expiry": driver[8],"available": True if driver[9] == 0 else False,"notes":driver[10],"license_front_url":driver[11],"license_back_url":driver[12]}
                drivers.append(driver_structure)
            return drivers
        else:
            return "NO_CONTENT"
    

    async def remove_driver_from_table(self,driver_id, user_id, account_id):
        remove_driver_response = await self.__mysqlOperations.delete_driver(driver_id,user_id,account_id)        
        return remove_driver_response
    
    async def update_driver_by_id(self,account_id,driver_information,driver_id):
        driver_response = await self.__mysqlOperations.update_driver(account_id,driver_information,driver_id)
        return driver_response

    async def get_routes_from_table(self,account_id):
        routes_response = await self.__mysqlOperations.select_routes(account_id)
        routes =[]
        if routes_response:
            for route in routes_response:
                route_structure = {"route_id":route[0],"route_name":route[1],"creation_date":route[2],"created_by":route[3]}
                routes.append(route_structure)
            return routes
        else:
            return "NO_CONTENT"


    async def get_waypoints_from_table(self,route_id):
            waypoints_response = await self.__mysqlOperations.select_waypoints(route_id)
            waypoints =[]
            if waypoints_response:
                for waypoint in waypoints_response:
                    waypoint_structure = {"waypoint_id":waypoint[0],"route_id":waypoint[1],"waypoint_order":waypoint[2],"waypoint_label":waypoint[3]}
                    waypoints.append(waypoint_structure)
                return waypoints
            else:
                return "NO_CONTENT"


    async def remove_route_from_table(self, account_id,route_id):
            remove_route_response = await self.__mysqlOperations.delete_route(account_id,route_id)
            return remove_route_response

    async def insert_trip_in_tables(self,account_id,user_id,trip_information):
        driver_id = trip_information.get("driver_id")
        driver_validation = await self.__mysqlOperations.select_driver_status(account_id,driver_id)
        driver_status = driver_validation[0][0]
        if driver_status ==1:
            return "DRIVER_IN_ROUTE"
        waypoints = trip_information.get("stops")
        for wp in waypoints:
            wp["expected_arrival"] = OperationsDB.mexico_to_utc(wp.get("expected_arrival"))
        trip_insertion = await self.__mysqlOperations.insert_trip(account_id,user_id,trip_information,waypoints)
        created_status = trip_insertion.get("created")

        if created_status:
            driver_update_status = await self.__mysqlOperations.update_driver_status(account_id,1,driver_id)
            return True
        else:
            return False



    async def get_trips_from_table(self,account_id):
        trips_response = await self.__mysqlOperations.select_trips(account_id)
        trips =[]
        if trips_response:
            for trip in trips_response:
                trip_structure = {"trip_id":trip[0],"display_id":trip[1],"vehicle":trip[2],"status":trip[3],"created_at":trip[4],"route":trip[5],"driver":trip[6],"created_by":trip[7]}
                trips.append(trip_structure)
            return trips
        else:
            return "NO_CONTENT"


    async def remove_trip_from_table(self,account_id,trip_id):
        remove_trip_response = await self.__mysqlOperations.delete_trip_assignment(account_id,trip_id)
        if remove_trip_response:            
            release_driver = await self.__mysqlOperations.update_driver_status(account_id,0,remove_trip_response)
        return remove_trip_response

    async def update_last_login_in_table(self,user_id,account_id):
        update_last_login = await self.__mysqlOperations.update_last_login(user_id,account_id)
        return update_last_login

    async def get_user_by_display_id(self,display_id,account_id,username):
        user_id_response = await self.__mysqlOperations.select_user_by_display_id(display_id,account_id,username)
        if user_id_response and len(user_id_response)>0:
            user_uuid = user_id_response[0][1]
            return user_uuid
        return None

    async def get_s3_url_from_driver(self, account_id, driver_id):
        url_response = await self.__mysqlOperations.select_driver_photo_key(account_id, driver_id)
        return url_response or {}


    async def create_protocol_profile(self, account_id, user_id, data: dict, rule_defs: dict, locked_rules: set):
        profile_id = str(uuid.uuid4())
        rule_rows, action_rows = [], []

        for r in data["rules"]:
            rule_id = str(uuid.uuid4())
            rule_rows.append((
                rule_id, profile_id, r["rule_type"],
                rule_defs[r["rule_type"]]["category"],
                int(r["is_enabled"]),
                int(r["rule_type"] in locked_rules),
                r["severity"], r["risk_impact"],
                r.get("threshold_value"), r.get("threshold_unit"),
                json.dumps(r["params"]) if r.get("params") else None,
            ))
            for i, a in enumerate(r.get("actions", [])):
                action_rows.append((
                    str(uuid.uuid4()), rule_id, a["action_type"],
                    a["delay_minutes"], int(a["escalate"]), i,
                    json.dumps(a["config"]) if a.get("config") else None,
                ))

        return await self.__mysqlOperations.create_protocol_profile_mysql(
            profile_id, account_id, user_id, data, rule_rows, action_rows
        )

    async def get_protocol_profiles_from_table(self, account_id):
        response = await self.__mysqlOperations.select_protocol_profiles(account_id)
        profiles = []
        if response:
            for p in response:
                profiles.append({
                    "id": p[0], "display_id": p[1], "name": p[2],
                    "description": p[3], "is_default": bool(p[4]),
                    "created_at": p[5], "created_by": p[6], "active_rules": p[7],
                })
            return profiles
        return "NO_CONTENT"

    async def remove_protocol_profile(self,account_id,protocol_id):
        delete_profile_result = await self.__mysqlOperations.delete_profile_protocol(account_id,protocol_id)
        return delete_profile_result

    async def select_clients_assinged_from_table(self,account_id,user_id):
        current_clients_response =  await self.__mysqlOperations.select_clients_assinged(account_id,user_id)
        return current_clients_response


    async def get_monitoring_information_from_table(self,account_id):
        monitoring_payload = []
        
        monitoring_response = await self.__mysqlOperations.select_active_trips(account_id)

        if not monitoring_response:
            return "NO_CONTENT"
        counter_response = await self.__mysqlOperations.select_active_trips_summary(account_id)
        if not counter_response:
            return "NO_CONTENT"
        for trip in monitoring_response:
            payload_response = {}
            payload_response["id"] = trip[0]
            payload_response["display_id"] = trip[1]
            payload_response["account_id"] = trip[2]
            payload_response["folio"] = trip[3]
            payload_response["trip_status"] = trip[4]
            payload_response["vehicle_name"] = trip[5]
            payload_response["vehicle_plate"] = trip[6]
            payload_response["route_name"] = trip[7]
            payload_response["client_id"] = trip[8]
            payload_response["client_name"] = trip[9]
            payload_response["driver_id"] = trip[10]
            payload_response["driver_name"] = trip[11]
            payload_response["employee_number"] = trip[12]
            payload_response["photo_url"] = trip[13]
            payload_response["protocol_profile_id"] = trip[14]
            payload_response["protocol_name"] = trip[15]
            payload_response["scheduled_departure"] = trip[16]
            payload_response["real_departure"] = trip[17]
            payload_response["eta_planned"] = trip[18]
            payload_response["eta"] = trip[19]
            payload_response["departure_delay_min"] = trip[20]
            payload_response["delay_stops"] = trip[21]
            payload_response["done_stops"] = trip[22]
            payload_response["total_stops"] = trip[23]
            payload_response["phase"] = trip[24]
            payload_response["last_latitude"] = trip[25]
            payload_response["last_longitude"] = trip[26]
            payload_response["last_speed_kmh"] = trip[27]
            payload_response["last_position_at"] = trip[28]
            payload_response["risk_score"] = trip[29]
            payload_response["open_events"] = trip[30]
            payload_response["display_status"] = trip[31]
            payload_response["hide_in_min"] = trip[32]
            payload_response["on_schedule"] = trip[33]
            payload_response["active_trips_sumary"] ={"active_trips":counter_response[0],"in_risk":counter_response[1],"logistic":counter_response[2],"slopes":counter_response[3]}

            
            monitoring_payload.append(payload_response)
        return monitoring_payload if len(monitoring_payload) > 0 else []

    async def alter_trip_status_in_table(self,account_id,trip_id,status):
        trip_status_response = await self.__mysqlOperations.update_trip_status(account_id,trip_id,status)
        if trip_status_response  and status == "in_progress":
            get_vehicle_in_trip = await self.__mysqlOperations.select_vehicle_information_for_trip(account_id,trip_id)
            if get_vehicle_in_trip:
                vehicle_information = get_vehicle_in_trip[0]
                event_message = {"type":"new_trip","account_id":account_id,"trip_id":trip_id,"vehicle_name":vehicle_information[0],"vehicle_plate":vehicle_information[1],"route_id":vehicle_information[2],"client_name":vehicle_information[3],"client":vehicle_information[4],"driver_id":vehicle_information[5]}
                event_message_parsed = json.dumps(event_message)
                sending_message = await self._rabbitOperations.publish_event_in_queue(event_message_parsed,"ts.route_os_events")
        return trip_status_response

    async def get_stops_information_from_table(self,trip_id:str):
        stops_information = await self.__mysqlOperations.select_stops_information(trip_id)
        stops_response =[]

        if not stops_information:
            return "NO_CONTENT"

        for stop in stops_information:
            stop_body = {
                "stop_sequence": stop[0],
                "name": stop[1],
                "lat": stop[2],
                "lng": stop[3],
                "scheduled_arrival": stop[4],
                "status": stop[5]
                }
            stops_response.append(stop_body)
        
        return stops_response


    async def get_driver_trips_from_table(self,driver_id,account_id):
        driver_trips = await self.__mysqlOperations.select_driver_trips(driver_id,account_id)
        driver_trips_response = []
        if not driver_trips:
            return "NO_CONTENT"

        for trip in driver_trips:
            trip_payload = {
                "folio":trip[0],
                "vehicle_name":trip[1],
                "vechile_plate":trip[2],
                "scheduled_departure":trip[3],
                "expected_arrival":trip[4],
                "status":trip[5]
            }
            driver_trips_response.append(trip_payload)
        return driver_trips_response

    async def get_id_enterprise_for_route(self,account_id,route_id):
        route_response = await self.__mysqlOperations.select_enterprise_id_by_route(account_id,route_id)
        if route_response:
            enterprise_id = route_response[0][2]
            return enterprise_id
        return None

    @staticmethod
    def utc_to_mexico(dt):
        if dt is None:
            return None
        return dt + timedelta(hours=6)

    async def update_point_in_table(self,account_id,point_information,point_id):
        return await self.__mysqlOperations.update_point(account_id,point_information,point_id)

    async def get_route_detail_from_table(self,account_id,route_id):
        route = await self.__mysqlOperations.select_route_detail(account_id,route_id)
        if not route:
            return None
        waypoints = await self.__mysqlOperations.select_route_waypoints_detail(route_id)
        trips_count = await self.__mysqlOperations.select_route_trips_count(account_id,route_id) or (0,0)
        return {
            "route_id": route[0],
            "display_id": route[1],
            "route_name": route[2],
            "client_id": route[3],
            "client_name": route[4],
            "starting_location": route[5],
            "created_at": route[6],
            "created_by": route[7],
            "active_trips": int(trips_count[0] or 0),
            "total_trips": int(trips_count[1] or 0),
            "points": [
                {
                    "waypoint_id": w[0],
                    "point_id": w[1],
                    "sequence_order": w[2],
                    "point_name": w[3],
                    "category": w[4],
                    "coordinates": [w[5],w[6]],
                    "radius": w[7]
                }
                for w in waypoints
            ]
        }

    async def update_route_in_table(self,account_id,route_id,route_information):
        points = route_information["points"]
        current = await self.__mysqlOperations.select_route_waypoints_detail(route_id)
        current_points = [w[1] for w in current]
        if current_points != points:
            trips_count = await self.__mysqlOperations.select_route_trips_count(account_id,route_id)
            if trips_count and int(trips_count[0] or 0) > 0:
                return "ROUTE_IN_USE"
        return await self.__mysqlOperations.update_route_with_waypoints(account_id,route_id,route_information,points)

    async def get_trip_detail_from_table(self,account_id,trip_id):
        trip = await self.__mysqlOperations.select_trip_detail(account_id,trip_id)
        if not trip:
            return None
        stops = await self.__mysqlOperations.select_trip_stops_detail(trip_id)
        return {
            "trip_id": trip[0],
            "display_id": trip[1],
            "route_id": trip[2],
            "driver_id": trip[3],
            "protocol_profile_id": trip[4],
            "driver_phone": trip[5],
            "driver_phone_secondary": trip[6],
            "folio": trip[7],
            "vehicle_name": trip[8],
            "vehicle_plate": trip[9],
            "status": trip[10],
            "scheduled_departure": trip[11],
            "stops": [
                {
                    "waypoint_id": s[0],
                    "sequence_order": s[1],
                    "dwell_time": s[2],
                    "expected_arrival": OperationsDB.utc_to_mexico(s[3]),
                    "label": s[4]
                }
                for s in stops
            ]
        }

    async def update_trip_in_table(self,account_id,trip_id,trip_information):
        trip = await self.__mysqlOperations.select_trip_detail(account_id,trip_id)
        if not trip:
            return "NOT_FOUND"
        stops = trip_information.get("stops") or []
        for wp in stops:
            wp["expected_arrival"] = OperationsDB.mexico_to_utc(wp.get("expected_arrival"))
        return await self.__mysqlOperations.update_trip_with_stops(account_id,trip_id,trip_information,stops,trip[3])

    async def get_protocol_profile_detail_from_table(self,account_id,profile_id):
        profile = await self.__mysqlOperations.select_protocol_profile_detail(account_id,profile_id)
        if not profile:
            return None
        rules = await self.__mysqlOperations.select_protocol_rules_detail(profile_id)
        actions = await self.__mysqlOperations.select_protocol_actions_detail(profile_id)
        actions_by_rule = {}
        for a in actions:
            actions_by_rule.setdefault(a[0],[]).append({
                "action_type": a[1],
                "delay_minutes": a[2],
                "escalate": bool(a[3]),
                "config": json.loads(a[4]) if a[4] else None
            })
        return {
            "id": profile[0],
            "display_id": profile[1],
            "name": profile[2],
            "description": profile[3],
            "is_default": bool(profile[4]),
            "created_at": profile[5],
            "created_by": profile[6],
            "active_trips": int(profile[7] or 0),
            "rules": [
                {
                    "rule_type": r[1],
                    "category": r[2],
                    "is_enabled": bool(r[3]),
                    "is_locked": bool(r[4]),
                    "severity": r[5],
                    "risk_impact": r[6],
                    "threshold_value": r[7],
                    "threshold_unit": r[8],
                    "params": json.loads(r[9]) if r[9] else None,
                    "actions": actions_by_rule.get(r[0],[])
                }
                for r in rules
            ]
        }

    async def update_protocol_profile_in_table(self,account_id,profile_id,data,rule_defs,locked_rules):
        rule_rows = []
        actions_by_type = {}
        for r in data["rules"]:
            rule_rows.append((
                str(uuid.uuid4()), profile_id, r["rule_type"],
                rule_defs[r["rule_type"]]["category"],
                int(r["is_enabled"]),
                int(r["rule_type"] in locked_rules),
                r["severity"], r["risk_impact"],
                r.get("threshold_value"), r.get("threshold_unit"),
                json.dumps(r["params"]) if r.get("params") else None,
            ))
            actions_by_type[r["rule_type"]] = r.get("actions", [])
        return await self.__mysqlOperations.update_protocol_profile_mysql(account_id,profile_id,data,rule_rows,actions_by_type)
