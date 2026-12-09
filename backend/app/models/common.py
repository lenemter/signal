from __future__ import annotations

from sqlalchemy import Column
from sqlalchemy import Enum as SAEnum

from services.music.dto import Service


def service_column() -> Column:
    """Create a VARCHAR(50)-backed Service enum column without a native DB enum type."""
    return Column(
        SAEnum(
            Service,
            native_enum=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
            length=50,
        ),
        index=True,
        nullable=False,
    )
