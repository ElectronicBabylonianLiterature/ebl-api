"""Curator-only maintenance for one explicit, verified photo binding."""

from ebl.context import Context
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.users.domain.user import User


def regenerate_images(
    context: Context, user: User, target: AnnotationTarget, annotation_revision: int
) -> dict:
    service = context.get_annotations_service()
    if not service:
        raise RuntimeError("Enable the media API for crop regeneration.")
    return service.regenerate(target, user, annotation_revision)


def main():
    raise SystemExit(
        "Bulk crop cleanup is disabled. Use regenerate_images with an authenticated "
        "curator, exact photo revision and current annotation revision."
    )


if __name__ == "__main__":
    main()
