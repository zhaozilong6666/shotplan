window.SHOTPLAN_DEMO = {
  "generated_by": "scripts/build_demo.py",
  "model": "mock",
  "date": "2026-10-04",
  "scenarios": {
    "standard": {
      "label": "标准需求",
      "brief": "10 月 4 日去西安拍唐制，6 小时，预算 1500 元，想要傍晚光线，1 个人。",
      "runs": {
        "good": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "tang"
            ],
            "preferences": [
              "傍晚光线"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.9688,
          "hard_pass": true,
          "issues": [],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "12:26",
                "end": "14:32",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "唐制妆造",
                "cost_cny": 400,
                "source_refs": [
                  "styles.json#tang"
                ],
                "notes": "含发型 90 分钟、着装 40 分钟；齐胸襦裙与大袖衫，配高髻与花钿；与唐风建筑最协调；室内妆造，避免户外补妆"
              },
              {
                "start": "14:32",
                "end": "14:52",
                "activity": "travel",
                "location_id": "qinglong_temple",
                "label": "转场至青龙寺",
                "cost_cny": 50,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "按知识库估算至少 20 分钟，含补妆与器材搬运"
              },
              {
                "start": "14:52",
                "end": "16:26",
                "activity": "shoot",
                "location_id": "qinglong_temple",
                "label": "青龙寺拍摄",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "客流低、树荫多，适合作为拥挤景点的备选；建议光线 16:26-18:26"
              },
              {
                "start": "16:26",
                "end": "16:51",
                "activity": "travel",
                "location_id": "guangren_temple",
                "label": "转场至广仁寺",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "按知识库估算至少 25 分钟，含补妆与器材搬运"
              },
              {
                "start": "16:51",
                "end": "18:26",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "广仁寺拍摄",
                "cost_cny": 300,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "红墙与经幡辨识度高，注意拍摄许可；建议光线 16:26-18:26"
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 126,
              "costume_minutes": 40
            },
            "total_cost_cny": 750,
            "alternatives": [
              {
                "trigger": "rain",
                "description": "遇雨或强风改至室内古风影棚，光线可控",
                "location_id": "indoor_studio"
              },
              {
                "trigger": "crowd",
                "description": "客流超预期时改去广仁寺，客流低且更从容",
                "location_id": "guangren_temple"
              }
            ],
            "assumptions": [
              "预约时长仅 6.0 小时，妆造压缩为 126 分钟（标准 130 分钟）",
              "黄金光线按 2026-10-04 所在季节估算为 16:26-18:26"
            ],
            "source_refs": [
              "styles.json#tang",
              "locations.json#qinglong_temple",
              "locations.json#guangren_temple"
            ]
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 15.0,
            "radius_cny": 750.0,
            "radius_ratio": 1.0,
            "zero_slack_count": 4,
            "verified": true,
            "hard_pass": true,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "12:26-14:32 唐制妆造",
              "location_id": "indoor_studio",
              "verified": true
            }
          },
          "faults": {
            "hard_pass": true,
            "single_point_count": 1,
            "same_match_count": 2,
            "weak_match_count": 0,
            "points": [
              {
                "location_id": "indoor_studio",
                "substitute": null,
                "match": "",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "该城市没有用途相同的室内棚（标签无重合，闭馆即无解）",
                "single_point": true
              },
              {
                "location_id": "qinglong_temple",
                "substitute": "guangren_temple",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              },
              {
                "location_id": "guangren_temple",
                "substitute": "big_wild_goose_pagoda",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              }
            ]
          },
          "recovery": {
            "hard_pass": true,
            "radius": 0,
            "repairable_radius": 15,
            "improved_count": 4,
            "gain_median": 72.5,
            "point_count": 5,
            "worst": {
              "slot_index": 4,
              "label": "16:51-18:26 广仁寺拍摄",
              "frozen": 15,
              "repairable": 15,
              "gain": 0.0,
              "action": "",
              "shoot_minutes_lost": 0,
              "score_delta": 0.0,
              "bound": 15.0
            }
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 30,
            "points": [
              {
                "target": 5,
                "achievable": true,
                "required_hours": 6.5,
                "added_minutes": 30,
                "score": 0.9563,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 10,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9437,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 15,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9313,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 20,
                "achievable": true,
                "required_hours": 7.5,
                "added_minutes": 90,
                "score": 0.9187,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 30,
                "achievable": true,
                "required_hours": 8.0,
                "added_minutes": 120,
                "score": 0.925,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              }
            ]
          },
          "simulation": {
            "trials": 100,
            "p_delivered": 0.84,
            "p_any": 0.84,
            "delivered": 61,
            "repaired": 23,
            "degraded": 0,
            "failed": 16,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        },
        "naive": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "tang"
            ],
            "preferences": [
              "傍晚光线"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.19,
          "hard_pass": false,
          "issues": [
            {
              "code": "TIME_OVERRUN",
              "severity": "hard",
              "message": "总时长 660 分钟，超出可用时长 360 分钟",
              "slot_index": null,
              "actual": "660 min",
              "expected": "<= 375 min",
              "suggestion": "删减一个拍摄点，或缩短妆造/拍摄时长"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 big_wild_goose_pagoda 到 nonexistent_palace 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 3,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 nonexistent_palace 到 datang_furong_garden 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 4,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "BUDGET_EXCEEDED",
              "severity": "hard",
              "message": "总花费 3000 元超出预算 1500 元",
              "slot_index": null,
              "actual": "3000 CNY",
              "expected": "<= 1500 CNY",
              "suggestion": "减少收费景点、改用免费场景或降低妆造套餐档位"
            },
            {
              "code": "UNKNOWN_LOCATION",
              "severity": "hard",
              "message": "引用了知识库中不存在的地点：'nonexistent_palace'",
              "slot_index": 3,
              "actual": "nonexistent_palace",
              "expected": "candidate_locations 中的 id",
              "suggestion": "换成知识库里真实存在的地点 id"
            },
            {
              "code": "SHOOT_TOO_SHORT",
              "severity": "soft",
              "message": "拍摄块 1 只有 30 分钟（预约 6 小时的门槛是 60 分钟）",
              "slot_index": 1,
              "actual": "",
              "expected": ">= 60 min",
              "suggestion": "合并相邻拍摄块或延长时长"
            },
            {
              "code": "NO_ALTERNATIVE",
              "severity": "soft",
              "message": "没有给出雨天/客流备选方案",
              "slot_index": null,
              "actual": "",
              "expected": ">= 1 条备选",
              "suggestion": "追加一条指向 indoor_fallback 的备选"
            },
            {
              "code": "NO_SOURCE_REF",
              "severity": "soft",
              "message": "缺少知识库引用，输出不可溯源",
              "slot_index": null,
              "actual": "0",
              "expected": ">= 2 条",
              "suggestion": "在 source_refs 中列出用到的 locations.json / styles.json 条目"
            }
          ],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "08:00",
                "end": "08:30",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "快速妆造",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "08:30",
                "end": "09:00",
                "activity": "shoot",
                "location_id": "big_wild_goose_pagoda",
                "label": "第一组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "09:00",
                "end": "10:00",
                "activity": "shoot",
                "location_id": "big_wild_goose_pagoda",
                "label": "第二组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "10:00",
                "end": "11:00",
                "activity": "shoot",
                "location_id": "nonexistent_palace",
                "label": "第三组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "11:00",
                "end": "19:00",
                "activity": "shoot",
                "location_id": "datang_furong_garden",
                "label": "第四组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 30
            },
            "total_cost_cny": 3000,
            "alternatives": [],
            "assumptions": [],
            "source_refs": []
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 0.0,
            "radius_cny": 0.0,
            "radius_ratio": 0.0,
            "zero_slack_count": 7,
            "verified": false,
            "hard_pass": false,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "08:00-08:30 快速妆造",
              "location_id": "indoor_studio",
              "verified": false
            }
          },
          "faults": {
            "hard_pass": false,
            "single_point_count": 0,
            "same_match_count": 0,
            "weak_match_count": 0,
            "points": []
          },
          "recovery": {
            "hard_pass": false,
            "radius": 0.0,
            "repairable_radius": 0.0,
            "improved_count": 0,
            "gain_median": 0.0,
            "point_count": 0,
            "worst": null
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 0,
            "points": []
          },
          "simulation": {
            "trials": 0,
            "p_delivered": 0.0,
            "p_any": 0.0,
            "delivered": 0,
            "repaired": 0,
            "degraded": 0,
            "failed": 0,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        }
      }
    },
    "tight-time": {
      "label": "只有 3 小时",
      "brief": "西安宋制，只有 3 小时，预算 1500 元。",
      "runs": {
        "good": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 3.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "song"
            ],
            "preferences": [
              "时间紧"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.9712,
          "hard_pass": true,
          "issues": [],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "15:26",
                "end": "16:29",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "宋制妆造",
                "cost_cny": 350,
                "source_refs": [
                  "styles.json#song"
                ],
                "notes": "含发型 70 分钟、着装 30 分钟；清雅窄袖、淡妆，适合园林与街巷的人文感；室内妆造，避免户外补妆"
              },
              {
                "start": "16:29",
                "end": "16:49",
                "activity": "travel",
                "location_id": "guangren_temple",
                "label": "转场至广仁寺",
                "cost_cny": 50,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "按知识库估算至少 20 分钟，含补妆与器材搬运"
              },
              {
                "start": "16:49",
                "end": "18:26",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "广仁寺拍摄",
                "cost_cny": 300,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "红墙与经幡辨识度高，注意拍摄许可；建议光线 16:26-18:26"
              }
            ],
            "styling": {
              "style_id": "song",
              "name": "宋制",
              "makeup_minutes": 63,
              "costume_minutes": 30
            },
            "total_cost_cny": 700,
            "alternatives": [
              {
                "trigger": "rain",
                "description": "遇雨或强风改至室内古风影棚，光线可控",
                "location_id": "indoor_studio"
              },
              {
                "trigger": "crowd",
                "description": "客流超预期时改去青龙寺，客流低且更从容",
                "location_id": "qinglong_temple"
              }
            ],
            "assumptions": [
              "预约时长仅 3.0 小时，妆造压缩为 63 分钟（标准 100 分钟）",
              "黄金光线按 2026-10-04 所在季节估算为 16:26-18:26"
            ],
            "source_refs": [
              "styles.json#song",
              "locations.json#guangren_temple"
            ]
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 15.0,
            "radius_cny": 800.0,
            "radius_ratio": 1.1429,
            "zero_slack_count": 2,
            "verified": true,
            "hard_pass": true,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "15:26-16:29 宋制妆造",
              "location_id": "indoor_studio",
              "verified": true
            }
          },
          "faults": {
            "hard_pass": true,
            "single_point_count": 1,
            "same_match_count": 1,
            "weak_match_count": 0,
            "points": [
              {
                "location_id": "indoor_studio",
                "substitute": null,
                "match": "",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "该城市没有用途相同的室内棚（标签无重合，闭馆即无解）",
                "single_point": true
              },
              {
                "location_id": "guangren_temple",
                "substitute": "big_wild_goose_pagoda",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              }
            ]
          },
          "recovery": {
            "hard_pass": true,
            "radius": 0,
            "repairable_radius": 15,
            "improved_count": 2,
            "gain_median": 52.0,
            "point_count": 3,
            "worst": {
              "slot_index": 2,
              "label": "16:49-18:26 广仁寺拍摄",
              "frozen": 15,
              "repairable": 15,
              "gain": 0.0,
              "action": "",
              "shoot_minutes_lost": 0,
              "score_delta": 0.0,
              "bound": 15.0
            }
          },
          "booking": {
            "current_hours": 3.0,
            "max_target": 30,
            "points": [
              {
                "target": 5,
                "achievable": true,
                "required_hours": 3.5,
                "added_minutes": 30,
                "score": 0.9587,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 10,
                "achievable": true,
                "required_hours": 3.5,
                "added_minutes": 30,
                "score": 0.9463,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 15,
                "achievable": true,
                "required_hours": 3.5,
                "added_minutes": 30,
                "score": 0.9337,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 20,
                "achievable": true,
                "required_hours": 4.0,
                "added_minutes": 60,
                "score": 0.9213,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 30,
                "achievable": true,
                "required_hours": 4.0,
                "added_minutes": 60,
                "score": 0.8962,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              }
            ]
          },
          "simulation": {
            "trials": 100,
            "p_delivered": 0.67,
            "p_any": 0.67,
            "delivered": 67,
            "repaired": 0,
            "degraded": 0,
            "failed": 33,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        },
        "naive": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 3.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "song"
            ],
            "preferences": [
              "时间紧"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.19,
          "hard_pass": false,
          "issues": [
            {
              "code": "TIME_OVERRUN",
              "severity": "hard",
              "message": "总时长 660 分钟，超出可用时长 180 分钟",
              "slot_index": null,
              "actual": "660 min",
              "expected": "<= 195 min",
              "suggestion": "删减一个拍摄点，或缩短妆造/拍摄时长"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 qinglong_temple 到 big_wild_goose_pagoda 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 2,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 big_wild_goose_pagoda 到 nonexistent_palace 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 3,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 nonexistent_palace 到 datang_furong_garden 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 4,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "BUDGET_EXCEEDED",
              "severity": "hard",
              "message": "总花费 3000 元超出预算 1500 元",
              "slot_index": null,
              "actual": "3000 CNY",
              "expected": "<= 1500 CNY",
              "suggestion": "减少收费景点、改用免费场景或降低妆造套餐档位"
            },
            {
              "code": "UNKNOWN_LOCATION",
              "severity": "hard",
              "message": "引用了知识库中不存在的地点：'nonexistent_palace'",
              "slot_index": 3,
              "actual": "nonexistent_palace",
              "expected": "candidate_locations 中的 id",
              "suggestion": "换成知识库里真实存在的地点 id"
            },
            {
              "code": "SHOOT_TOO_SHORT",
              "severity": "soft",
              "message": "拍摄块 1 只有 30 分钟（预约 3 小时的门槛是 45 分钟）",
              "slot_index": 1,
              "actual": "",
              "expected": ">= 45 min",
              "suggestion": "合并相邻拍摄块或延长时长"
            },
            {
              "code": "NO_ALTERNATIVE",
              "severity": "soft",
              "message": "没有给出雨天/客流备选方案",
              "slot_index": null,
              "actual": "",
              "expected": ">= 1 条备选",
              "suggestion": "追加一条指向 indoor_fallback 的备选"
            },
            {
              "code": "NO_SOURCE_REF",
              "severity": "soft",
              "message": "缺少知识库引用，输出不可溯源",
              "slot_index": null,
              "actual": "0",
              "expected": ">= 2 条",
              "suggestion": "在 source_refs 中列出用到的 locations.json / styles.json 条目"
            }
          ],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "08:00",
                "end": "08:30",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "快速妆造",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "08:30",
                "end": "09:00",
                "activity": "shoot",
                "location_id": "qinglong_temple",
                "label": "第一组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "09:00",
                "end": "10:00",
                "activity": "shoot",
                "location_id": "big_wild_goose_pagoda",
                "label": "第二组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "10:00",
                "end": "11:00",
                "activity": "shoot",
                "location_id": "nonexistent_palace",
                "label": "第三组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "11:00",
                "end": "19:00",
                "activity": "shoot",
                "location_id": "datang_furong_garden",
                "label": "第四组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 30
            },
            "total_cost_cny": 3000,
            "alternatives": [],
            "assumptions": [],
            "source_refs": []
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 0.0,
            "radius_cny": 0.0,
            "radius_ratio": 0.0,
            "zero_slack_count": 7,
            "verified": false,
            "hard_pass": false,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "08:00-08:30 快速妆造",
              "location_id": "indoor_studio",
              "verified": false
            }
          },
          "faults": {
            "hard_pass": false,
            "single_point_count": 0,
            "same_match_count": 0,
            "weak_match_count": 0,
            "points": []
          },
          "recovery": {
            "hard_pass": false,
            "radius": 0.0,
            "repairable_radius": 0.0,
            "improved_count": 0,
            "gain_median": 0.0,
            "point_count": 0,
            "worst": null
          },
          "booking": {
            "current_hours": 3.0,
            "max_target": 0,
            "points": []
          },
          "simulation": {
            "trials": 0,
            "p_delivered": 0.0,
            "p_any": 0.0,
            "delivered": 0,
            "repaired": 0,
            "degraded": 0,
            "failed": 0,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        }
      }
    },
    "tight-budget": {
      "label": "预算 800 元",
      "brief": "西安民国旗装，6 小时，预算只有 800 元。",
      "runs": {
        "good": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 800,
            "party_size": 1,
            "styles": [
              "republic"
            ],
            "preferences": [
              "控制预算"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.9938,
          "hard_pass": true,
          "issues": [],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "12:26",
                "end": "13:51",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "民国旗装妆造",
                "cost_cny": 300,
                "source_refs": [
                  "styles.json#republic"
                ],
                "notes": "含发型 60 分钟、着装 25 分钟；妆造最快，预算紧张或时间紧时的稳妥选择；室内妆造，避免户外补妆"
              },
              {
                "start": "13:51",
                "end": "14:11",
                "activity": "travel",
                "location_id": "qinglong_temple",
                "label": "转场至青龙寺",
                "cost_cny": 50,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "按知识库估算至少 20 分钟，含补妆与器材搬运"
              },
              {
                "start": "14:11",
                "end": "16:06",
                "activity": "shoot",
                "location_id": "qinglong_temple",
                "label": "青龙寺拍摄",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "客流低、树荫多，适合作为拥挤景点的备选；建议光线 16:26-18:26"
              },
              {
                "start": "16:06",
                "end": "16:31",
                "activity": "travel",
                "location_id": "guangren_temple",
                "label": "转场至广仁寺",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "按知识库估算至少 25 分钟，含补妆与器材搬运"
              },
              {
                "start": "16:31",
                "end": "18:26",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "广仁寺拍摄",
                "cost_cny": 300,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "红墙与经幡辨识度高，注意拍摄许可；建议光线 16:26-18:26"
              }
            ],
            "styling": {
              "style_id": "republic",
              "name": "民国旗装",
              "makeup_minutes": 85,
              "costume_minutes": 25
            },
            "total_cost_cny": 650,
            "alternatives": [
              {
                "trigger": "rain",
                "description": "遇雨或强风改至室内古风影棚，光线可控",
                "location_id": "indoor_studio"
              },
              {
                "trigger": "crowd",
                "description": "客流超预期时改去广仁寺，客流低且更从容",
                "location_id": "guangren_temple"
              }
            ],
            "assumptions": [
              "黄金光线按 2026-10-04 所在季节估算为 16:26-18:26"
            ],
            "source_refs": [
              "styles.json#republic",
              "locations.json#qinglong_temple",
              "locations.json#guangren_temple"
            ]
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 15.0,
            "radius_cny": 150.0,
            "radius_ratio": 0.2308,
            "zero_slack_count": 4,
            "verified": true,
            "hard_pass": true,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "12:26-13:51 民国旗装妆造",
              "location_id": "indoor_studio",
              "verified": true
            }
          },
          "faults": {
            "hard_pass": true,
            "single_point_count": 1,
            "same_match_count": 2,
            "weak_match_count": 0,
            "points": [
              {
                "location_id": "indoor_studio",
                "substitute": null,
                "match": "",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "该城市没有用途相同的室内棚（标签无重合，闭馆即无解）",
                "single_point": true
              },
              {
                "location_id": "qinglong_temple",
                "substitute": "guangren_temple",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              },
              {
                "location_id": "guangren_temple",
                "substitute": "big_wild_goose_pagoda",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              }
            ]
          },
          "recovery": {
            "hard_pass": true,
            "radius": 0,
            "repairable_radius": 15,
            "improved_count": 4,
            "gain_median": 87.5,
            "point_count": 5,
            "worst": {
              "slot_index": 4,
              "label": "16:31-18:26 广仁寺拍摄",
              "frozen": 15,
              "repairable": 15,
              "gain": 0.0,
              "action": "",
              "shoot_minutes_lost": 0,
              "score_delta": 0.0,
              "bound": 15.0
            }
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 30,
            "points": [
              {
                "target": 5,
                "achievable": true,
                "required_hours": 6.5,
                "added_minutes": 30,
                "score": 0.9688,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 10,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9437,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 15,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9313,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 20,
                "achievable": true,
                "required_hours": 7.5,
                "added_minutes": 90,
                "score": 0.9187,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 30,
                "achievable": true,
                "required_hours": 8.0,
                "added_minutes": 120,
                "score": 0.9,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              }
            ]
          },
          "simulation": {
            "trials": 100,
            "p_delivered": 0.84,
            "p_any": 0.84,
            "delivered": 61,
            "repaired": 23,
            "degraded": 0,
            "failed": 16,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        },
        "naive": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 800,
            "party_size": 1,
            "styles": [
              "republic"
            ],
            "preferences": [
              "控制预算"
            ],
            "must_include": [],
            "avoid": []
          },
          "score": 0.19,
          "hard_pass": false,
          "issues": [
            {
              "code": "TIME_OVERRUN",
              "severity": "hard",
              "message": "总时长 660 分钟，超出可用时长 360 分钟",
              "slot_index": null,
              "actual": "660 min",
              "expected": "<= 375 min",
              "suggestion": "删减一个拍摄点，或缩短妆造/拍摄时长"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 guangren_temple 到 big_wild_goose_pagoda 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 2,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 big_wild_goose_pagoda 到 nonexistent_palace 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 3,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 nonexistent_palace 到 datang_furong_garden 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 4,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "BUDGET_EXCEEDED",
              "severity": "hard",
              "message": "总花费 1600 元超出预算 800 元",
              "slot_index": null,
              "actual": "1600 CNY",
              "expected": "<= 800 CNY",
              "suggestion": "减少收费景点、改用免费场景或降低妆造套餐档位"
            },
            {
              "code": "UNKNOWN_LOCATION",
              "severity": "hard",
              "message": "引用了知识库中不存在的地点：'nonexistent_palace'",
              "slot_index": 3,
              "actual": "nonexistent_palace",
              "expected": "candidate_locations 中的 id",
              "suggestion": "换成知识库里真实存在的地点 id"
            },
            {
              "code": "SHOOT_TOO_SHORT",
              "severity": "soft",
              "message": "拍摄块 1 只有 30 分钟（预约 6 小时的门槛是 60 分钟）",
              "slot_index": 1,
              "actual": "",
              "expected": ">= 60 min",
              "suggestion": "合并相邻拍摄块或延长时长"
            },
            {
              "code": "NO_ALTERNATIVE",
              "severity": "soft",
              "message": "没有给出雨天/客流备选方案",
              "slot_index": null,
              "actual": "",
              "expected": ">= 1 条备选",
              "suggestion": "追加一条指向 indoor_fallback 的备选"
            },
            {
              "code": "NO_SOURCE_REF",
              "severity": "soft",
              "message": "缺少知识库引用，输出不可溯源",
              "slot_index": null,
              "actual": "0",
              "expected": ">= 2 条",
              "suggestion": "在 source_refs 中列出用到的 locations.json / styles.json 条目"
            }
          ],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "08:00",
                "end": "08:30",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "快速妆造",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "08:30",
                "end": "09:00",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "第一组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "09:00",
                "end": "10:00",
                "activity": "shoot",
                "location_id": "big_wild_goose_pagoda",
                "label": "第二组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "10:00",
                "end": "11:00",
                "activity": "shoot",
                "location_id": "nonexistent_palace",
                "label": "第三组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "11:00",
                "end": "19:00",
                "activity": "shoot",
                "location_id": "datang_furong_garden",
                "label": "第四组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 30
            },
            "total_cost_cny": 1600,
            "alternatives": [],
            "assumptions": [],
            "source_refs": []
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 0.0,
            "radius_cny": 0.0,
            "radius_ratio": 0.0,
            "zero_slack_count": 7,
            "verified": false,
            "hard_pass": false,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "08:00-08:30 快速妆造",
              "location_id": "indoor_studio",
              "verified": false
            }
          },
          "faults": {
            "hard_pass": false,
            "single_point_count": 0,
            "same_match_count": 0,
            "weak_match_count": 0,
            "points": []
          },
          "recovery": {
            "hard_pass": false,
            "radius": 0.0,
            "repairable_radius": 0.0,
            "improved_count": 0,
            "gain_median": 0.0,
            "point_count": 0,
            "worst": null
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 0,
            "points": []
          },
          "simulation": {
            "trials": 0,
            "p_delivered": 0.0,
            "p_any": 0.0,
            "delivered": 0,
            "repaired": 0,
            "degraded": 0,
            "failed": 0,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        }
      }
    },
    "avoid": {
      "label": "排除热门景点",
      "brief": "西安唐制，6 小时，预算 1500 元；避开大唐芙蓉园和大雁塔，想要人少。",
      "runs": {
        "good": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "tang"
            ],
            "preferences": [
              "人少"
            ],
            "must_include": [],
            "avoid": [
              "datang_furong_garden",
              "big_wild_goose_pagoda"
            ]
          },
          "score": 0.9688,
          "hard_pass": true,
          "issues": [],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "12:26",
                "end": "14:32",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "唐制妆造",
                "cost_cny": 400,
                "source_refs": [
                  "styles.json#tang"
                ],
                "notes": "含发型 90 分钟、着装 40 分钟；齐胸襦裙与大袖衫，配高髻与花钿；与唐风建筑最协调；室内妆造，避免户外补妆"
              },
              {
                "start": "14:32",
                "end": "14:52",
                "activity": "travel",
                "location_id": "qinglong_temple",
                "label": "转场至青龙寺",
                "cost_cny": 50,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "按知识库估算至少 20 分钟，含补妆与器材搬运"
              },
              {
                "start": "14:52",
                "end": "16:26",
                "activity": "shoot",
                "location_id": "qinglong_temple",
                "label": "青龙寺拍摄",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#qinglong_temple"
                ],
                "notes": "客流低、树荫多，适合作为拥挤景点的备选；建议光线 16:26-18:26"
              },
              {
                "start": "16:26",
                "end": "16:51",
                "activity": "travel",
                "location_id": "guangren_temple",
                "label": "转场至广仁寺",
                "cost_cny": 0,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "按知识库估算至少 25 分钟，含补妆与器材搬运"
              },
              {
                "start": "16:51",
                "end": "18:26",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "广仁寺拍摄",
                "cost_cny": 300,
                "source_refs": [
                  "locations.json#guangren_temple"
                ],
                "notes": "红墙与经幡辨识度高，注意拍摄许可；建议光线 16:26-18:26"
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 126,
              "costume_minutes": 40
            },
            "total_cost_cny": 750,
            "alternatives": [
              {
                "trigger": "rain",
                "description": "遇雨或强风改至室内古风影棚，光线可控",
                "location_id": "indoor_studio"
              },
              {
                "trigger": "crowd",
                "description": "客流超预期时改去广仁寺，客流低且更从容",
                "location_id": "guangren_temple"
              }
            ],
            "assumptions": [
              "预约时长仅 6.0 小时，妆造压缩为 126 分钟（标准 130 分钟）",
              "黄金光线按 2026-10-04 所在季节估算为 16:26-18:26"
            ],
            "source_refs": [
              "styles.json#tang",
              "locations.json#qinglong_temple",
              "locations.json#guangren_temple"
            ]
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 15.0,
            "radius_cny": 750.0,
            "radius_ratio": 1.0,
            "zero_slack_count": 4,
            "verified": true,
            "hard_pass": true,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "12:26-14:32 唐制妆造",
              "location_id": "indoor_studio",
              "verified": true
            }
          },
          "faults": {
            "hard_pass": true,
            "single_point_count": 1,
            "same_match_count": 2,
            "weak_match_count": 0,
            "points": [
              {
                "location_id": "indoor_studio",
                "substitute": null,
                "match": "",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "该城市没有用途相同的室内棚（标签无重合，闭馆即无解）",
                "single_point": true
              },
              {
                "location_id": "qinglong_temple",
                "substitute": "guangren_temple",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              },
              {
                "location_id": "guangren_temple",
                "substitute": "qinglong_temple",
                "match": "same",
                "extra_cost_cny": 0,
                "shift_minutes": 0,
                "reason": "可替代",
                "single_point": false
              }
            ]
          },
          "recovery": {
            "hard_pass": true,
            "radius": 0,
            "repairable_radius": 15,
            "improved_count": 4,
            "gain_median": 72.5,
            "point_count": 5,
            "worst": {
              "slot_index": 4,
              "label": "16:51-18:26 广仁寺拍摄",
              "frozen": 15,
              "repairable": 15,
              "gain": 0.0,
              "action": "",
              "shoot_minutes_lost": 0,
              "score_delta": 0.0,
              "bound": 15.0
            }
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 30,
            "points": [
              {
                "target": 5,
                "achievable": true,
                "required_hours": 6.5,
                "added_minutes": 30,
                "score": 0.9563,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 10,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9437,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 15,
                "achievable": true,
                "required_hours": 7.0,
                "added_minutes": 60,
                "score": 0.9313,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 20,
                "achievable": true,
                "required_hours": 7.5,
                "added_minutes": 90,
                "score": 0.9187,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              },
              {
                "target": 30,
                "achievable": true,
                "required_hours": 8.0,
                "added_minutes": 120,
                "score": 0.925,
                "hard_pass": true,
                "note": "延长预约即可，不用砍拍摄"
              }
            ]
          },
          "simulation": {
            "trials": 100,
            "p_delivered": 0.84,
            "p_any": 0.84,
            "delivered": 61,
            "repaired": 23,
            "degraded": 0,
            "failed": 16,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        },
        "naive": {
          "status": "ok",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 6.0,
            "budget_cny": 1500,
            "party_size": 1,
            "styles": [
              "tang"
            ],
            "preferences": [
              "人少"
            ],
            "must_include": [],
            "avoid": [
              "datang_furong_garden",
              "big_wild_goose_pagoda"
            ]
          },
          "score": 0.19,
          "hard_pass": false,
          "issues": [
            {
              "code": "TIME_OVERRUN",
              "severity": "hard",
              "message": "总时长 660 分钟，超出可用时长 360 分钟",
              "slot_index": null,
              "actual": "660 min",
              "expected": "<= 375 min",
              "suggestion": "删减一个拍摄点，或缩短妆造/拍摄时长"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 guangren_temple 到 big_wild_goose_pagoda 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 2,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 big_wild_goose_pagoda 到 nonexistent_palace 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 3,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "TRANSFER_BUFFER",
              "severity": "hard",
              "message": "从 nonexistent_palace 到 datang_furong_garden 只留了 0 分钟转场（知识库估算至少 20 分钟）",
              "slot_index": 4,
              "actual": "0 min",
              "expected": ">= 20 min",
              "suggestion": "在两段拍摄之间插入一个 travel 时间块"
            },
            {
              "code": "BUDGET_EXCEEDED",
              "severity": "hard",
              "message": "总花费 3000 元超出预算 1500 元",
              "slot_index": null,
              "actual": "3000 CNY",
              "expected": "<= 1500 CNY",
              "suggestion": "减少收费景点、改用免费场景或降低妆造套餐档位"
            },
            {
              "code": "UNKNOWN_LOCATION",
              "severity": "hard",
              "message": "引用了知识库中不存在的地点：'nonexistent_palace'",
              "slot_index": 3,
              "actual": "nonexistent_palace",
              "expected": "candidate_locations 中的 id",
              "suggestion": "换成知识库里真实存在的地点 id"
            },
            {
              "code": "AVOIDED_LOCATION",
              "severity": "hard",
              "message": "方案使用了被排除的地点：big_wild_goose_pagoda, datang_furong_garden",
              "slot_index": null,
              "actual": "big_wild_goose_pagoda, datang_furong_garden",
              "expected": "不出现 big_wild_goose_pagoda, datang_furong_garden",
              "suggestion": "换成 avoid 之外的地点，或从请求里移除该排除项"
            },
            {
              "code": "SHOOT_TOO_SHORT",
              "severity": "soft",
              "message": "拍摄块 1 只有 30 分钟（预约 6 小时的门槛是 60 分钟）",
              "slot_index": 1,
              "actual": "",
              "expected": ">= 60 min",
              "suggestion": "合并相邻拍摄块或延长时长"
            },
            {
              "code": "NO_ALTERNATIVE",
              "severity": "soft",
              "message": "没有给出雨天/客流备选方案",
              "slot_index": null,
              "actual": "",
              "expected": ">= 1 条备选",
              "suggestion": "追加一条指向 indoor_fallback 的备选"
            },
            {
              "code": "NO_SOURCE_REF",
              "severity": "soft",
              "message": "缺少知识库引用，输出不可溯源",
              "slot_index": null,
              "actual": "0",
              "expected": ">= 2 条",
              "suggestion": "在 source_refs 中列出用到的 locations.json / styles.json 条目"
            }
          ],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [
              {
                "start": "08:00",
                "end": "08:30",
                "activity": "makeup",
                "location_id": "indoor_studio",
                "label": "快速妆造",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "08:30",
                "end": "09:00",
                "activity": "shoot",
                "location_id": "guangren_temple",
                "label": "第一组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "09:00",
                "end": "10:00",
                "activity": "shoot",
                "location_id": "big_wild_goose_pagoda",
                "label": "第二组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "10:00",
                "end": "11:00",
                "activity": "shoot",
                "location_id": "nonexistent_palace",
                "label": "第三组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              },
              {
                "start": "11:00",
                "end": "19:00",
                "activity": "shoot",
                "location_id": "datang_furong_garden",
                "label": "第四组",
                "cost_cny": 0,
                "source_refs": [],
                "notes": ""
              }
            ],
            "styling": {
              "style_id": "tang",
              "name": "唐制",
              "makeup_minutes": 30
            },
            "total_cost_cny": 3000,
            "alternatives": [],
            "assumptions": [],
            "source_refs": []
          },
          "feasibility": null,
          "fragility": {
            "radius_minutes": 0.0,
            "spare_minutes": 0.0,
            "radius_cny": 0.0,
            "radius_ratio": 0.0,
            "zero_slack_count": 7,
            "verified": false,
            "hard_pass": false,
            "weakest": {
              "channel": "overtime",
              "unit": "min",
              "limit": 0.0,
              "breaks_at": 1.0,
              "rule_code": "TIME_OVERLAP",
              "observed_code": "TIME_OVERLAP",
              "slot_index": 0,
              "label": "08:00-08:30 快速妆造",
              "location_id": "indoor_studio",
              "verified": false
            }
          },
          "faults": {
            "hard_pass": false,
            "single_point_count": 0,
            "same_match_count": 0,
            "weak_match_count": 0,
            "points": []
          },
          "recovery": {
            "hard_pass": false,
            "radius": 0.0,
            "repairable_radius": 0.0,
            "improved_count": 0,
            "gain_median": 0.0,
            "point_count": 0,
            "worst": null
          },
          "booking": {
            "current_hours": 6.0,
            "max_target": 0,
            "points": []
          },
          "simulation": {
            "trials": 0,
            "p_delivered": 0.0,
            "p_any": 0.0,
            "delivered": 0,
            "repaired": 0,
            "degraded": 0,
            "failed": 0,
            "assumptions": {
              "delay_probability": 0.55,
              "delay_minutes": [
                5,
                30
              ],
              "closure_probability": 0.1,
              "name": "默认"
            }
          }
        }
      }
    },
    "infeasible": {
      "label": "预算不足（会拒绝）",
      "brief": "预算 200 元，只有 1.5 小时，西安唐制。",
      "runs": {
        "good": {
          "status": "infeasible",
          "provider": "mock",
          "request": {
            "city": "xian",
            "date": "2026-10-04",
            "hours": 1.5,
            "budget_cny": 200,
            "party_size": 1,
            "styles": [
              "tang"
            ],
            "preferences": [],
            "must_include": [],
            "avoid": []
          },
          "score": 0.0,
          "hard_pass": false,
          "issues": [
            {
              "code": "INFEASIBLE",
              "severity": "hard",
              "message": "需求不可满足：预算 200 元低于最低可执行方案成本 350 元",
              "slot_index": null,
              "actual": "",
              "expected": "一份可执行且满足全部硬约束的方案",
              "suggestion": "把预算提高到至少 350 元，或改用最简妆造套餐与免费场景"
            }
          ],
          "plan": {
            "city": "xian",
            "date": "2026-10-04",
            "slots": [],
            "styling": {},
            "total_cost_cny": 0,
            "alternatives": [],
            "assumptions": [],
            "source_refs": []
          },
          "feasibility": {
            "feasible": false,
            "headline": "预算 200 元低于最低可执行方案成本 350 元",
            "reasons": [
              {
                "code": "BUDGET_BELOW_MINIMUM",
                "message": "预算 200 元低于最低可执行方案成本 350 元",
                "shortfall": "还差 150 元",
                "suggestion": "把预算提高到至少 350 元，或改用最简妆造套餐与免费场景"
              }
            ],
            "minimums": {
              "min_budget_cny": 350,
              "min_hours": 1.5,
              "min_styling_cny": 300,
              "min_location_cny": 0,
              "transfer_cost_cny": 50,
              "supported_cities": [
                "beijing",
                "chengdu",
                "hangzhou",
                "kaifeng",
                "luoyang",
                "nanjing",
                "suzhou",
                "xian"
              ]
            }
          },
          "fragility": null,
          "faults": null,
          "recovery": null,
          "booking": null,
          "simulation": null
        }
      }
    }
  }
};
