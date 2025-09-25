import os, json, uuid, urllib.parse, boto3, random
from boto3.dynamodb.conditions import Key

ddb = boto3.resource("dynamodb")
TABLE = ddb.Table(os.environ["TABLE_NAME"])
USER_PK = os.environ.get("USER_KEY", "USER#default")

def _resp(code, body, origin="*"):
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET,POST,PATCH,DELETE,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type"
        },
        "body": json.dumps(body)
    }

def _parse(event):
    method = (event.get("requestContext", {})
                  .get("http", {})
                  .get("method", "GET")).upper()
    path = event.get("rawPath", "/")
    qs = event.get("queryStringParameters") or {}
    try:
        body = json.loads(event.get("body") or "{}")
    except Exception:
        body = {}
    headers = event.get("headers") or {}
    origin = headers.get("origin") or headers.get("Origin") or "*"
    return method, path, qs, body, origin

def _id_from(path, prefix="/items/"):
    if prefix in path:
        return urllib.parse.unquote(path.split(prefix, 1)[1])
    return ""

def lambda_handler(event, context):
    method, path, qs, body, origin = _parse(event)

    # ROUTES:
    # POST /items        -> create
    # GET  /items        -> list all
    # GET  /items/{id}   -> get one
    # PATCH /items/{id}  -> update (only provided fields)
    # DELETE /items/{id} -> delete
    # POST /outfits 
    # GET /outfits 
    # GET /outfits/suggest

    # CREATE
    if method == "POST" and path.endswith("/items"):
        name = (body.get("name") or "").strip()
        type_ = (body.get("type") or "").strip()
        color = (body.get("color") or "").strip()
        tags  = body.get("tags") or []
        if not name:
            return _resp(400, {"error":"name is required"}, origin)
        if not isinstance(tags, list):
            return _resp(400, {"error":"tags must be a list"}, origin)

        item_id = str(uuid.uuid4())[:8]
        item = {
            "pk": USER_PK,
            "sk": f"ITEM#{item_id}",
            "id": item_id,
            "name": name,
            "type": type_,
            "color": color,
            "tags": tags
        }
        TABLE.put_item(Item=item)
        return _resp(201, item, origin)

    # LIST
    if method == "GET" and path.endswith("/items"):
        res = TABLE.query(
            KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("ITEM#")
        )
        items = res.get("Items", [])
        out = [{
            "id": x["id"],
            "name": x.get("name"),
            "type": x.get("type"),
            "color": x.get("color"),
            "tags": x.get("tags", [])
        } for x in items]
        return _resp(200, {"count": len(out), "items": out}, origin)

    # GET ONE
    if method == "GET" and "/items/" in path:
        item_id = _id_from(path)
        key = {"pk": USER_PK, "sk": f"ITEM#{item_id}"}
        res = TABLE.get_item(Key=key)
        it = res.get("Item")
        if not it:
            return _resp(404, {"error":"not found"}, origin)
        return _resp(200, it, origin)

    # PATCH (update only provided fields)
    if method == "PATCH" and "/items/" in path:
        item_id = _id_from(path)
        if not item_id:
            return _resp(400, {"error":"missing id"}, origin)

        expr_parts = []
        eav = {}
        ean = {}

        if "name" in body:
            expr_parts.append("#n=:n")
            eav[":n"] = (body.get("name") or "").strip()
            ean["#n"] = "name"

        if "type" in body:
            expr_parts.append("type=:t")
            eav[":t"] = (body.get("type") or "").strip()

        if "color" in body:
            expr_parts.append("color=:c")
            eav[":c"] = (body.get("color") or "").strip()

        if "tags" in body:
            tags_val = body.get("tags")
            if not isinstance(tags_val, list):
                return _resp(400, {"error":"tags must be a list"}, origin)
            expr_parts.append("tags=:g")
            eav[":g"] = tags_val

        if not expr_parts:
            return _resp(400, {"error":"no fields to update"}, origin)

        set_expr = "SET " + ", ".join(expr_parts)
        key = {"pk": USER_PK, "sk": f"ITEM#{item_id}"}
        kwargs = {
            "Key": key,
            "UpdateExpression": set_expr,
            "ExpressionAttributeValues": eav,
            "ReturnValues": "ALL_NEW"
        }
        if ean:
            kwargs["ExpressionAttributeNames"] = ean

        try:
            res = TABLE.update_item(**kwargs)
        except TABLE.meta.client.exceptions.ConditionalCheckFailedException:
            return _resp(404, {"error":"not found"}, origin)

        return _resp(200, res["Attributes"], origin)

    # DELETE
    if method == "DELETE" and "/items/" in path:
        item_id = _id_from(path)
        if not item_id:
            return _resp(400, {"error":"missing id"}, origin)
        key = {"pk": USER_PK, "sk": f"ITEM#{item_id}"}
        TABLE.delete_item(Key=key)
        return _resp(200, {"deleted": item_id}, origin)

    # CREATE outfit
    if method == "POST" and path.endswith("/outfits"):
        name = (body.get("name") or "").strip()
        item_ids = body.get("items") or []
        if not name:
            return _resp(400, {"error":"name is required"}, origin)
        if not isinstance(item_ids, list):
            return _resp(400, {"error":"items must be a list of IDs"}, origin)

        outfit_id = str(uuid.uuid4())[:8]
        outfit = {
            "pk": USER_PK,
            "sk": f"OUTFIT#{outfit_id}",
            "id": outfit_id,
            "name": name,
            "items": item_ids
        }
        TABLE.put_item(Item=outfit)
        return _resp(201, outfit, origin)

    # LIST outfits
    if method == "GET" and path.endswith("/outfits"):
        res = TABLE.query(
            KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("OUTFIT#")
        )
        outfits = res.get("Items", [])
        return _resp(200, {"count": len(outfits), "outfits": outfits}, origin)

    # SUGGEST outfit (random pick)
    if method == "GET" and path.endswith("/outfits/suggest"):
        res = TABLE.query(
            KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("OUTFIT#")
        )
        outfits = res.get("Items", [])
        if not outfits:
            return _resp(404, {"error":"no outfits saved"}, origin)
        suggestion = random.choice(outfits)
        return _resp(200, suggestion, origin)

    return _resp(404, {"error":"route not found"}, origin)