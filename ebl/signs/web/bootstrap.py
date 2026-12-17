import falcon

from ebl.context import Context
from ebl.fragmentarium.application.cropped_annotations_service import (
    CroppedAnnotationService,
)
from ebl.signs.web.mes_zl_kap2 import MesZlAnhang2Resource, MesZlKap2Resource
from ebl.signs.web.sign_search import SignsSearch
from ebl.signs.web.signs import (
    SignsResource,
    SignsListResource,
    SignsOrderResource,
    TransliterationResource,
)
from ebl.signs.web.cropped_annotations import (
    CroppedAnnotationsResource,
    ClusterCroppedAnnotationsResource,
)


def create_signs_routes(api: falcon.App, context: Context) -> None:
    signs_search = SignsSearch(context.sign_repository)
    signs = SignsResource(context.sign_repository)
    ordered_signs = SignsOrderResource(context.sign_repository)

    cropped_service = CroppedAnnotationService(
        context.annotations_repository,
        context.cropped_sign_images_repository,
        context.fragment_repository,
        context.media,
    )

    signs_images = CroppedAnnotationsResource(cropped_service)
    cluster_images = ClusterCroppedAnnotationsResource(cropped_service)

    atf_parser = TransliterationResource(context.sign_repository)
    signs_all = SignsListResource(context.sign_repository)
    mes_zl_kap2 = MesZlKap2Resource(
        context.sign_repository, context.mes_zl_kap2_repository
    )
    mes_zl_anhang2 = MesZlAnhang2Resource(
        context.sign_repository, context.mes_zl_kap2_repository
    )

    api.add_route("/signs", signs_search)
    api.add_route("/signs/{sign_name}", signs)
    api.add_route("/signs/{sign_name}/meszl-kap2", mes_zl_kap2)
    api.add_route("/signs/{sign_name}/meszl-anhang2", mes_zl_anhang2)
    api.add_route("/signs/{sign_name}/images", signs_images)
    api.add_route("/signs/{sign_name}/images/cluster/{cluster_id}", cluster_images)

    api.add_route("/signs/all", signs_all)
    api.add_route("/signs/{sign_name}/{sort_era}", ordered_signs)
    api.add_route("/signs/transliteration/{line}", atf_parser)
