import boto3
from uuid import uuid4

s3 = boto3.client("s3")

def create_upload_url(user_id: str) -> dict:
    key = f"screenshots/{user_id}/{uuid4()}.jpg"
    url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": "my-workout-uploads", "Key": key, "ContentType": "image/jpeg"},
        ExpiresIn=300,
    )
    return {"upload_url": url, "key": key}