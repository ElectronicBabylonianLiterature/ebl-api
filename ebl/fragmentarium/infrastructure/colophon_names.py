def colophon_names_query(name_regex: str) -> list[dict]:
    return [
        {"$unwind": "$colophon.individuals"},
        {
            "$project": {
                "names": [
                    "$colophon.individuals.name.value",
                    "$colophon.individuals.sonOf.value",
                    "$colophon.individuals.grandsonOf.value",
                    "$colophon.individuals.family.value",
                ]
            }
        },
        {"$unwind": "$names"},
        {
            "$match": {
                "names": {
                    "$regex": rf"{name_regex}",
                    "$options": "i",
                }
            }
        },
        {"$group": {"_id": None, "unique_names": {"$addToSet": "$names"}}},
        {"$unwind": "$unique_names"},
        {"$sort": {"unique_names": 1}},
        {"$project": {"_id": 0, "name": "$unique_names"}},
    ]
