-- ShopLite schema, roles and grants. Safe to run more than once.
-- Plain SQL, run by a superuser while connected to the ShopLite database.
-- Role passwords are not set here; they are assigned separately.

CREATE TABLE IF NOT EXISTS products (
    sku         text        PRIMARY KEY,
    name        text        NOT NULL,
    category    text        NOT NULL,
    price_cents integer     NOT NULL CHECK (price_cents > 0),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS products_category_idx ON products (category);

CREATE TABLE IF NOT EXISTS inventory (
    sku        text        PRIMARY KEY REFERENCES products (sku),
    stock      integer     NOT NULL CHECK (stock >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS orders (
    id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      text        NOT NULL,
    sku          text        NOT NULL REFERENCES products (sku),
    quantity     integer     NOT NULL CHECK (quantity > 0),
    amount_cents integer     NOT NULL CHECK (amount_cents >= 0),
    status       text        NOT NULL CHECK (status IN ('pending', 'paid', 'failed', 'cancelled')),
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_created_at_idx ON orders (created_at);

-- One role per service. Services without database access cannot log in.
DO $$
DECLARE
    spec record;
BEGIN
    FOR spec IN
        SELECT * FROM (VALUES
            ('shoplite_gateway',   'NOLOGIN'),
            ('shoplite_auth',      'NOLOGIN'),
            ('shoplite_payment',   'NOLOGIN'),
            ('shoplite_catalog',   'LOGIN'),
            ('shoplite_inventory', 'LOGIN'),
            ('shoplite_order',     'LOGIN')
        ) AS roles (name, login)
    LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = spec.name) THEN
            EXECUTE format('CREATE ROLE %I', spec.name);
        END IF;
        EXECUTE format('ALTER ROLE %I %s', spec.name, spec.login);
    END LOOP;

    EXECUTE format('REVOKE CONNECT, TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO shoplite_catalog, shoplite_inventory, shoplite_order',
        current_database()
    );
END
$$;

GRANT USAGE ON SCHEMA public TO shoplite_catalog, shoplite_inventory, shoplite_order;

GRANT SELECT ON products TO shoplite_catalog, shoplite_inventory;  -- inventory quotes prices
GRANT SELECT, UPDATE ON inventory TO shoplite_inventory;
GRANT SELECT, INSERT, UPDATE ON orders TO shoplite_order;
