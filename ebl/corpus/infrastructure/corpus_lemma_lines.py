def rejoin_lemma_lines(count_matches_per_item: bool = True) -> list[dict]:
    return [
        {
            "$group": {
                "_id": {
                    "stage": "$stage",
                    "name": "$name",
                    "textId": "$textId",
                    "lineIndex": "$lineIndex",
                    "variantIndex": "$variantIndex",
                },
            }
        },
        {"$replaceRoot": {"newRoot": "$_id"}},
        {"$sort": {"lineIndex": 1, "variantIndex": 1}},
        {
            "$group": {
                "_id": {
                    "stage": "$stage",
                    "name": "$name",
                    "textId": "$textId",
                },
                "lines": {"$push": "$lineIndex"},
                "variants": {"$push": "$variantIndex"},
                **({"matchCount": {"$sum": 1}} if count_matches_per_item else {}),
            }
        },
        {
            "$project": {
                "_id": False,
                "stage": "$_id.stage",
                "name": "$_id.name",
                "textId": "$_id.textId",
                "lines": True,
                "variants": True,
                **({"matchCount": True} if count_matches_per_item else {}),
            }
        },
    ]
