from __future__ import annotations

import pandas as pd

FEATURE_COLUMNS = [
    "road_index", "average_speed", "total_vehicle_count", "traffic_density",
    "hour", "day_of_week", "minute_of_day",
]


def build_features(frame: pd.DataFrame, road_vocabulary: dict[str, int]) -> pd.DataFrame:
    result = pd.DataFrame(index=frame.index)
    result["road_index"] = frame["road_id"].astype(str).map(road_vocabulary).fillna(-1).astype("int32")
    result["average_speed"] = frame["average_speed"].astype(float)
    result["total_vehicle_count"] = frame["total_vehicle_count"].astype(float)
    result["traffic_density"] = frame["traffic_density"].astype(float)
    timestamps = pd.to_datetime(frame["time_window_start"], utc=True)
    result["hour"] = timestamps.dt.hour.astype(float)
    result["day_of_week"] = timestamps.dt.dayofweek.astype(float)
    result["minute_of_day"] = (timestamps.dt.hour * 60 + timestamps.dt.minute).astype(float)
    return result[FEATURE_COLUMNS]
