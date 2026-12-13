import json
def render_json(value):
    return json.dumps(value, sort_keys=True)
