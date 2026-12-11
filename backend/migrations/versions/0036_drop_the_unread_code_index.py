"""Drop indexed_symbols and code_edges: the index is built and read in memory, never from these tables.

Every review wrote a symbol and an edge row per symbol and per call, and nothing ever selected from either: the
inventory route reads `indexed_files`, and the analysis reads the index object the run built. Storage and write time
grew with every review for data no code path read, and a reader of the schema believed a queryable index existed.

`indexed_files` stays: it is what the inventory route answers with. The tables come back with the query that needs
them, in the same change that adds it.
"""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS code_edges CASCADE")
    op.execute("DROP TABLE IF EXISTS indexed_symbols CASCADE")


def downgrade() -> None:
    """Restore both tables as 0001 created them, with their foreign keys, checks and indexes."""
    op.execute(
        """
        CREATE TABLE indexed_symbols (
            id UUID DEFAULT gen_random_uuid() NOT NULL,
            project_id UUID NOT NULL,
            snapshot_id UUID NOT NULL,
            file_id UUID NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            span JSONB NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_indexed_symbols PRIMARY KEY (id),
            CONSTRAINT uq_indexed_symbols_project_id_id UNIQUE (project_id, id),
            CONSTRAINT uq_indexed_symbols_project_id_snapshot_id_id UNIQUE (project_id, snapshot_id, id),
            CONSTRAINT fk_indexed_symbols_project_id_snapshot_id_file_id_indexed_files
                FOREIGN KEY (project_id, snapshot_id, file_id)
                REFERENCES indexed_files (project_id, snapshot_id, id) ON DELETE RESTRICT
        )
        """
    )
    op.execute("CREATE INDEX ix_indexed_symbols_project_id_snapshot_id_file_id "
               "ON indexed_symbols (project_id, snapshot_id, file_id)")
    op.execute(
        """
        CREATE TABLE code_edges (
            id UUID DEFAULT gen_random_uuid() NOT NULL,
            project_id UUID NOT NULL,
            snapshot_id UUID NOT NULL,
            source_id UUID NOT NULL,
            target_id UUID,
            relation TEXT NOT NULL,
            resolution_state TEXT DEFAULT 'resolved' NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            CONSTRAINT pk_code_edges PRIMARY KEY (id),
            CONSTRAINT uq_code_edges_project_id_id UNIQUE (project_id, id),
            CONSTRAINT fk_code_edges_project_id_snapshot_id_source_id_indexed_symbols
                FOREIGN KEY (project_id, snapshot_id, source_id)
                REFERENCES indexed_symbols (project_id, snapshot_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_code_edges_project_id_snapshot_id_target_id_indexed_symbols
                FOREIGN KEY (project_id, snapshot_id, target_id)
                REFERENCES indexed_symbols (project_id, snapshot_id, id) ON DELETE RESTRICT,
            CONSTRAINT ck_code_edges_resolution_state CHECK (resolution_state IN ('resolved', 'unresolved')),
            CONSTRAINT ck_code_edges_unresolved_has_no_target
                CHECK ((resolution_state = 'resolved') = (target_id IS NOT NULL))
        )
        """
    )
    op.execute("CREATE INDEX ix_code_edges_project_id_snapshot_id_source_id "
               "ON code_edges (project_id, snapshot_id, source_id)")
    op.execute("CREATE INDEX ix_code_edges_project_id_snapshot_id_target_id "
               "ON code_edges (project_id, snapshot_id, target_id)")
