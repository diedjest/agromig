-- Постоянный идентификатор карточки связывает её редакции. В списке по умолчанию видна текущая.
CREATE TABLE records (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('run','scenario')),
    current_revision integer NOT NULL CHECK (current_revision >= 0)
);

-- При сохранении добавляется редакция. Сценарий может ссылаться на редакцию прохода на момент подбора.
CREATE TABLE revisions (
    record_id uuid NOT NULL REFERENCES records(id),
    revision integer NOT NULL CHECK (revision > 0),
    operation_id uuid NOT NULL UNIQUE,
    request_hash text NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    header jsonb NOT NULL,
    run_id uuid,
    run_revision integer,
    PRIMARY KEY (record_id, revision),
    FOREIGN KEY (run_id, run_revision) REFERENCES revisions(record_id, revision) MATCH FULL
);
CREATE INDEX revisions_run ON revisions(run_id, run_revision);

CREATE TABLE samples (
    record_id uuid NOT NULL,
    revision integer NOT NULL,
    ordinal integer NOT NULL,
    sample_id uuid NOT NULL,
    side text NOT NULL CHECK (side IN ('in','out')),
    taken_at timestamptz,
    data jsonb NOT NULL,
    PRIMARY KEY (record_id, revision, sample_id),
    FOREIGN KEY (record_id, revision) REFERENCES revisions
);
CREATE TABLE intervals (
    record_id uuid NOT NULL,
    revision integer NOT NULL,
    ordinal integer NOT NULL,
    data jsonb NOT NULL,
    PRIMARY KEY (record_id, revision, ordinal),
    FOREIGN KEY (record_id, revision) REFERENCES revisions
);
CREATE TABLE readings (LIKE intervals INCLUDING ALL);
ALTER TABLE readings ADD FOREIGN KEY (record_id, revision) REFERENCES revisions;

-- При импорте в советчик выходная влажность исключается уже на уровне выборки проб.
CREATE VIEW input_samples AS
SELECT record_id, revision, ordinal, data
FROM samples WHERE side = 'in';

-- Отчёт привязан к двум конкретным пробам и редакциям, по которым его рассчитали.
CREATE TABLE comparisons (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL,
    run_revision integer NOT NULL,
    scenario_id uuid NOT NULL,
    scenario_revision integer NOT NULL,
    inlet_id uuid NOT NULL,
    outlet_id uuid NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    result jsonb NOT NULL,
    FOREIGN KEY (run_id,run_revision,inlet_id) REFERENCES samples(record_id,revision,sample_id),
    FOREIGN KEY (run_id,run_revision,outlet_id) REFERENCES samples(record_id,revision,sample_id),
    FOREIGN KEY (scenario_id,scenario_revision) REFERENCES revisions(record_id,revision)
);
CREATE INDEX comparisons_run ON comparisons(run_id,run_revision);
