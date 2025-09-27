import os, json, uuid, urllib.parse, boto3, random, base64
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
            "Access-Control-Allow-Headers": "Content-Type,x-api-key"
        },
        "body": json.dumps(body)
    }

def _parsed_body(event):
    b = event.get("body")
    if b is None:
        return {}
    if event.get("isBase64Encoded"):
        try:
            b = base64.b64decode(b).decode("utf-8", "ignore")
        except Exception as e:
            print({"error": "base64 decode failed", "e": str(e)})
            return {}
    try:
        return json.loads(b) if isinstance(b, str) else (b or {})
    except Exception as e:
        print({"error": "json parse failed", "e": str(e), "body": b})
        return {}

def _parse(event):
    method = (event.get("requestContext", {})
                  .get("http", {})
                  .get("method", event.get("httpMethod", "GET"))).upper()
    path = event.get("rawPath") or event.get("path") or "/"
    qs = event.get("queryStringParameters") or {}
    headers = event.get("headers") or {}
    origin = headers.get("origin") or headers.get("Origin") or "*"
    body = _parsed_body(event)
    # path segments for robust routing
    parts = [p for p in path.strip("/").split("/") if p]  # "/outfits/123" -> ["outfits","123"]
    return method, path, parts, qs, body, origin

def _valid_item_ids():
    """Return a set of all existing item IDs for this user."""
    res = TABLE.query(
        KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("ITEM#")
    )
    return {it["id"] for it in res.get("Items", [])}

def lambda_handler(event, context):
    method, path, parts, qs, body, origin = _parse(event)

    # CORS preflight
    if method == "OPTIONS":
        return _resp(200, {"ok": True}, origin)

    # -----------------------
    # ITEMS ROUTES
    # -----------------------
    # POST /items -> create
    if method == "POST" and parts == ["items"]:
        name = (body.get("name") or "").strip()
        type_ = (body.get("type") or "").strip()
        color = (body.get("color") or "").strip()
        tags  = body.get("tags") or []
        if not name:
            return _resp(400, {"error": "name is required"}, origin)
        if not isinstance(tags, list):
            return _resp(400, {"error": "tags must be a list"}, origin)
        # Guard: DynamoDB doesn't allow empty strings
        clean_tags = []
        for t in tags:
            if t is None: 
                continue
            s = str(t).strip()
            if s == "":
                return _resp(400, {"error": "tags cannot contain empty strings"}, origin)
            clean_tags.append(s)

        item_id = str(uuid.uuid4())[:8]
        item = {
            "pk": USER_PK,
            "sk": f"ITEM#{item_id}",
            "id": item_id,
            "name": name,
            "type": type_,
            "color": color,
            "tags": clean_tags
        }
        TABLE.put_item(Item=item)
        return _resp(201, item, origin)

    # GET /items -> list
    if method == "GET" and parts == ["items"]:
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

    # GET /items/{id}
    if method == "GET" and len(parts) == 2 and parts[0] == "items":
        item_id = parts[1]
        key = {"pk": USER_PK, "sk": f"ITEM#{item_id}"}
        res = TABLE.get_item(Key=key)
        it = res.get("Item")
        if not it:
            return _resp(404, {"error": "not found"}, origin)
        return _resp(200, it, origin)

    # PATCH /items/{id} (UpdateExpression style, with guards)
    if method == "PATCH" and len(parts) == 2 and parts[0] == "items":
        item_id = parts[1]
        if not item_id:
            return _resp(400, {"error": "missing id"}, origin)

        expr_parts, eav, ean = [], {}, {}

        if "name" in body:
            new_name = (body.get("name") or "").strip()
            if new_name == "":
                return _resp(400, {"error": "name cannot be empty"}, origin)
            expr_parts.append("#n=:n")
            eav[":n"] = new_name
            ean["#n"] = "name"  # reserved word guard

        if "type" in body:
            new_type = (body.get("type") or "").strip()
            if new_type == "":
                return _resp(400, {"error": "type cannot be empty"}, origin)
            expr_parts.append("#ty=:t")
            eav[":t"] = new_type
            ean["#ty"] = "type"

        if "color" in body:
            new_color = (body.get("color") or "").strip()
            if new_color == "":
                return _resp(400, {"error": "color cannot be empty"}, origin)
            expr_parts.append("color=:c")
            eav[":c"] = new_color

        if "tags" in body:
            tags_val = body.get("tags")
            if not isinstance(tags_val, list):
                return _resp(400, {"error": "tags must be a list"}, origin)
            clean_tags = []
            for t in tags_val:
                if t is None: 
                    continue
                s = str(t).strip()
                if s == "":
                    return _resp(400, {"error": "tags cannot contain empty strings"}, origin)
                clean_tags.append(s)
            expr_parts.append("tags=:g")
            eav[":g"] = clean_tags

        if not expr_parts:
            return _resp(400, {"error": "no fields to update"}, origin)

        kwargs = {
            "Key": {"pk": USER_PK, "sk": f"ITEM#{item_id}"},
            "UpdateExpression": "SET " + ", ".join(expr_parts),
            "ExpressionAttributeValues": eav,
            "ReturnValues": "ALL_NEW"
        }
        if ean:
            kwargs["ExpressionAttributeNames"] = ean

        try:
            res = TABLE.update_item(**kwargs)
            return _resp(200, res["Attributes"], origin)
        except Exception as e:
            print({"item_patch_error": str(e), "kwargs": kwargs})
            return _resp(500, {"error": "patch failed", "details": str(e)}, origin)

    # DELETE /items/{id}
    if method == "DELETE" and len(parts) == 2 and parts[0] == "items":
        item_id = parts[1]
        if not item_id:
            return _resp(400, {"error": "missing id"}, origin)
        key = {"pk": USER_PK, "sk": f"ITEM#{item_id}"}
        TABLE.delete_item(Key=key)
        return _resp(200, {"deleted": item_id}, origin)

    # -----------------------
    # OUTFITS ROUTES
    # -----------------------
    # POST /outfits -> create
    if method == "POST" and parts == ["outfits"]:
        name = (body.get("name") or "").strip()
        item_ids = body.get("items") or []
        if not name:
            return _resp(400, {"error": "name is required"}, origin)
        if not isinstance(item_ids, list):
            return _resp(400, {"error": "items must be a list of IDs"}, origin)
        clean_ids = []
        for it in item_ids:
            if it is None: 
                continue
            s = str(it).strip()
            if s == "":
                return _resp(400, {"error": "items cannot contain empty strings"}, origin)
            clean_ids.append(s)

        # ✅ Validate item IDs exist
        valid_ids = _valid_item_ids()
        for iid in clean_ids:
            if iid not in valid_ids:
                return _resp(400, {"error": f"invalid item id: {iid}"}, origin)

        outfit_id = str(uuid.uuid4())[:8]

        outfit = {
            "pk": USER_PK,
            "sk": f"OUTFIT#{outfit_id}",
            "id": outfit_id,
            "name": name,
            "items": clean_ids
        }
        TABLE.put_item(Item=outfit)
        return _resp(201, outfit, origin)

    # GET /outfits -> list
    if method == "GET" and parts == ["outfits"]:
        res = TABLE.query(
            KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("OUTFIT#")
        )
        outfits = res.get("Items", [])
        return _resp(200, {"count": len(outfits), "outfits": outfits}, origin)

    # GET /outfits/suggest
    if method == "GET" and len(parts) == 2 and parts[0] == "outfits" and parts[1] == "suggest":
        res = TABLE.query(
            KeyConditionExpression=Key("pk").eq(USER_PK) & Key("sk").begins_with("OUTFIT#")
        )
        outfits = res.get("Items", [])
        if not outfits:
            return _resp(404, {"error": "no outfits saved"}, origin)
        suggestion = random.choice(outfits)
        return _resp(200, suggestion, origin)

    # GET /outfits/{id}
    if method == "GET" and len(parts) == 2 and parts[0] == "outfits":
        outfit_id = parts[1]
        key = {"pk": USER_PK, "sk": f"OUTFIT#{outfit_id}"}
        res = TABLE.get_item(Key=key)
        ot = res.get("Item")
        if not ot:
            return _resp(404, {"error": "not found"}, origin)
        return _resp(200, ot, origin)

    # PATCH /outfits/{id}  (safe merge: get -> modify -> put)
    if method == "PATCH" and len(parts) == 2 and parts[0] == "outfits":
        outfit_id = parts[1]
        if not outfit_id:
            return _resp(400, {"error": "missing id"}, origin)

        key = {"pk": USER_PK, "sk": f"OUTFIT#{outfit_id}"}
        cur = TABLE.get_item(Key=key).get("Item")
        if not cur:
            return _resp(404, {"error": "not found"}, origin)

        changed = False

        if "name" in body:
            new_name = (body.get("name") or "").strip()
            if new_name == "":
                return _resp(400, {"error": "name cannot be empty"}, origin)
            cur["name"] = new_name
            changed = True

        if "items" in body:
            items_val = body.get("items")
            if not isinstance(items_val, list):
                return _resp(400, {"error": "items must be a list of IDs"}, origin)
            clean = []
            for it in items_val:
                if it is None:
                    continue
                s = str(it).strip()
                if s == "":
                    return _resp(400, {"error": "items cannot contain empty strings"}, origin)
                clean.append(s)

            # ✅ Validate new item IDs exist
            valid_ids = _valid_item_ids()
            for iid in clean:
                if iid not in valid_ids:
                    return _resp(400, {"error": f"invalid item id: {iid}"}, origin)

            cur["items"] = clean
            changed = True

        if not changed:
            return _resp(400, {"error": "no fields to update"}, origin)

        try:
            TABLE.put_item(Item=cur)
            return _resp(200, cur, origin)
        except Exception as e:
            print({"outfit_put_error": str(e), "item": cur})
            return _resp(500, {"error": "patch failed", "details": str(e)}, origin)

    # DELETE /outfits/{id}
    if method == "DELETE" and len(parts) == 2 and parts[0] == "outfits":
        outfit_id = parts[1]
        if not outfit_id:
            return _resp(400, {"error": "missing id"}, origin)
        key = {"pk": USER_PK, "sk": f"OUTFIT#{outfit_id}"}
        TABLE.delete_item(Key=key)
        return _resp(200, {"deleted": outfit_id}, origin)

    # Fallback
    return _resp(404, {"error": "route not found"}, origin)
