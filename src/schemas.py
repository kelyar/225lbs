from datetime import date
from pydantic import BaseModel, Field

class SetEntry(BaseModel):
    exercise: str                      # e.g. "Bench Press"
    weight_kg: float = Field(gt=0)     # must be greater than 0
    reps: int = Field(gt=0, le=100)    # 1 to 100
    set_number: int | None = None      # optional

class WorkoutExtraction(BaseModel):
    workout_date: date | None = None
    sets: list[SetEntry]               # a list of SetEntry objects
    unreadable_regions: list[str] = [] # things the model couldn't read