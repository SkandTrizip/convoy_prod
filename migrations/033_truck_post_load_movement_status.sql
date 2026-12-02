-- Truck posts get two more facts about the truck: is it Empty or Loaded, and is it Idle or Running.
-- Additive and safe to re-run: two nullable columns, no backfill. Posts made before this stay NULL
-- (the app simply shows no status for them).

ALTER TABLE truck_routes ADD COLUMN IF NOT EXISTS load_status VARCHAR(16);
ALTER TABLE truck_routes ADD COLUMN IF NOT EXISTS movement_status VARCHAR(16);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_truck_routes_load_status') THEN
        ALTER TABLE truck_routes ADD CONSTRAINT ck_truck_routes_load_status
            CHECK (load_status IS NULL OR load_status IN ('empty', 'loaded'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_truck_routes_movement_status') THEN
        ALTER TABLE truck_routes ADD CONSTRAINT ck_truck_routes_movement_status
            CHECK (movement_status IS NULL OR movement_status IN ('idle', 'running'));
    END IF;
END
$$;
