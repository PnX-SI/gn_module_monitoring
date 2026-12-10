"""[import] allow the "no value" mapping of empty nomenclature values in monitoring destinations

Revision ID: b5e7d9f1a2c3
Revises: d7e13ce42cac
Create Date: 2026-11-29 15:00:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b5e7d9f1a2c3"
down_revision = "d7e13ce42cac"
branch_labels = None
depends_on = "a3f1c2d4e5b6"  # GeoNature : gn_imports.bib_destinations.allow_nomenclature_no_value


def upgrade():
    op.execute("""
        UPDATE gn_imports.bib_destinations d
        SET allow_nomenclature_no_value = TRUE
        FROM gn_monitoring.t_module_complements mc
        WHERE d.id_module = mc.id_module
        """)


def downgrade():
    op.execute("""
        UPDATE gn_imports.bib_destinations d
        SET allow_nomenclature_no_value = FALSE
        FROM gn_monitoring.t_module_complements mc
        WHERE d.id_module = mc.id_module
        """)
