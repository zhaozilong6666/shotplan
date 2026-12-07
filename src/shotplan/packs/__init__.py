"""两个领域包：旅拍与会议室。同一套内核，不同的原语实现。"""

from .meeting import MeetingPack
from .travel import TravelPack

__all__ = ["MeetingPack", "TravelPack"]
