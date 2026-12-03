from marshmallow import Schema, fields

from ebl.fragmentarium.application.findspot_map_data_service import MappedFindspot


class _MappedFindspotSchema(Schema):
    findspot_id = fields.Method("serialize_findspot_id", data_key="findspotId")
    site_id = fields.Method("serialize_site_id", data_key="siteId")
    site_name = fields.Method("serialize_site_name", data_key="siteName")
    polygon_ids = fields.Method("serialize_polygon_ids", data_key="polygonIds")
    location_precision = fields.Method(
        "serialize_location_precision", data_key="locationPrecision"
    )
    match_method = fields.Method("serialize_match_method", data_key="matchMethod")
    sector = fields.Method("serialize_sector")
    area = fields.Method("serialize_area")
    building = fields.Method("serialize_building")
    room = fields.Method("serialize_room")

    def serialize_findspot_id(self, obj: MappedFindspot) -> int:
        return obj.findspot.id_

    def serialize_site_id(self, obj: MappedFindspot) -> str:
        return obj.site_id

    def serialize_site_name(self, obj: MappedFindspot) -> str:
        return obj.site_name

    def serialize_polygon_ids(self, obj: MappedFindspot) -> list[str]:
        return list(obj.map_location.polygon_ids)

    def serialize_location_precision(self, obj: MappedFindspot) -> str:
        return obj.map_location.location_precision.value

    def serialize_match_method(self, obj: MappedFindspot) -> str:
        return obj.map_location.match_method.value

    def serialize_sector(self, obj: MappedFindspot) -> str | None:
        return obj.findspot.sector or None

    def serialize_area(self, obj: MappedFindspot) -> str | None:
        return obj.findspot.area or None

    def serialize_building(self, obj: MappedFindspot) -> str | None:
        return obj.findspot.building or None

    def serialize_room(self, obj: MappedFindspot) -> str | None:
        return obj.findspot.room or None


class FindspotMapDataSchema(_MappedFindspotSchema):
    accessible_fragment_count = fields.Integer(
        data_key="accessibleFragmentCount", dump_only=True
    )


class FindspotMapLocationSchema(_MappedFindspotSchema):
    source = fields.String(attribute="map_location.source", dump_only=True)
    source_revision = fields.String(
        attribute="map_location.source_revision",
        data_key="sourceRevision",
        dump_only=True,
    )
