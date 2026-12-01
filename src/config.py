from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")
    
    aws_region: str = "us-east-1"
    vision_model_id: str
    embed_model_id: str = "amazon.titan-embed-text-v2:0"
    
    
settings = Settings()