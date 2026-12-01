import boto3
import config
from schemas import WorkoutExtraction

bedrock = boto3.client("bedrock-runtime", region_name=config.aws_region)

def extract_workout(image_bytes: bytes) -> WorkoutExtraction:
    resp = bedrock.converse(
        modelId=config.vision_model_id,
        system=[{"text": "Extract strength-training sets from workout app screenshots. "
                         "Never guess unreadable values; list them in unreadable_regions."}],
        messages=[{
            "role": "user",
            "content": [
                {"image": {"format": "jpeg", "source": {"bytes": image_bytes}}},
                {"text": "Extract every set you can read."},
            ],
        }],
        toolConfig={
            "tools": [{"toolSpec": {
                "name": "record_workout",
                "description": "Record the sets found in the screenshot.",
                "inputSchema": {"json": WorkoutExtraction.model_json_schema()},
            }}],
            "toolChoice": {"tool": {"name": "record_workout"}},
        },
        inferenceConfig={"maxTokens": 1500, "temperature": 0},
    )
    blocks = resp["output"]["message"]["content"]
    tool_input = next(b["toolUse"]["input"] for b in blocks if "toolUse" in b)
    return WorkoutExtraction.model_validate(tool_input)