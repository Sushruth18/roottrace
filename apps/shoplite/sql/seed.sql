-- ShopLite reference data: 50 products and their stock. Safe to run more than once;
-- running it again restores the original stock levels.

INSERT INTO products (sku, name, category, price_cents) VALUES
    ('ELE-001', 'Wireless Mouse',              'electronics', 2499),
    ('ELE-002', 'Mechanical Keyboard',         'electronics', 8999),
    ('ELE-003', 'USB-C Hub 7-in-1',            'electronics', 3999),
    ('ELE-004', '27-inch Monitor',             'electronics', 22999),
    ('ELE-005', 'Noise Cancelling Headphones', 'electronics', 17999),
    ('ELE-006', 'Webcam 1080p',                'electronics', 4999),
    ('ELE-007', 'Portable SSD 1TB',            'electronics', 9999),
    ('ELE-008', 'Bluetooth Speaker',           'electronics', 3499),
    ('ELE-009', 'Power Bank 20000mAh',         'electronics', 2999),
    ('ELE-010', 'Smart Plug',                  'electronics', 1499),
    ('HOM-001', 'Ceramic Mug Set',             'home',        2199),
    ('HOM-002', 'Cotton Bath Towel',           'home',        1799),
    ('HOM-003', 'LED Desk Lamp',               'home',        3299),
    ('HOM-004', 'Memory Foam Pillow',          'home',        3999),
    ('HOM-005', 'Wall Clock',                  'home',        2499),
    ('HOM-006', 'Scented Candle',              'home',        1299),
    ('HOM-007', 'Storage Basket',              'home',        1599),
    ('HOM-008', 'Throw Blanket',               'home',        2999),
    ('HOM-009', 'Indoor Plant Pot',            'home',        1199),
    ('HOM-010', 'Door Mat',                    'home',        999),
    ('KIT-001', 'Chef Knife',                  'kitchen',     4599),
    ('KIT-002', 'Non-stick Frying Pan',        'kitchen',     2899),
    ('KIT-003', 'Electric Kettle',             'kitchen',     3199),
    ('KIT-004', 'French Press',                'kitchen',     2599),
    ('KIT-005', 'Bamboo Cutting Board',        'kitchen',     1899),
    ('KIT-006', 'Digital Kitchen Scale',       'kitchen',     1699),
    ('KIT-007', 'Glass Food Containers',       'kitchen',     2799),
    ('KIT-008', 'Silicone Spatula Set',        'kitchen',     1099),
    ('KIT-009', 'Stainless Steel Pot',         'kitchen',     5499),
    ('KIT-010', 'Spice Rack',                  'kitchen',     2299),
    ('OFF-001', 'A5 Notebook Pack',            'office',      1199),
    ('OFF-002', 'Gel Pen Set',                 'office',      899),
    ('OFF-003', 'Ergonomic Chair Cushion',     'office',      3599),
    ('OFF-004', 'Monitor Stand',               'office',      2999),
    ('OFF-005', 'Desk Organiser',              'office',      1999),
    ('OFF-006', 'Whiteboard 60x90',            'office',      4299),
    ('OFF-007', 'Sticky Notes Bundle',         'office',      699),
    ('OFF-008', 'Laptop Sleeve',               'office',      2199),
    ('OFF-009', 'Cable Management Kit',        'office',      1399),
    ('OFF-010', 'Paper Shredder',              'office',      6999),
    ('SPO-001', 'Yoga Mat',                    'sports',      2499),
    ('SPO-002', 'Adjustable Dumbbell',         'sports',      7999),
    ('SPO-003', 'Resistance Band Set',         'sports',      1599),
    ('SPO-004', 'Insulated Water Bottle',      'sports',      1899),
    ('SPO-005', 'Skipping Rope',               'sports',      799),
    ('SPO-006', 'Foam Roller',                 'sports',      2099),
    ('SPO-007', 'Cycling Gloves',              'sports',      1499),
    ('SPO-008', 'Running Belt',                'sports',      1299),
    ('SPO-009', 'Camping Headlamp',            'sports',      1799),
    ('SPO-010', 'Gym Duffel Bag',              'sports',      3299)
ON CONFLICT (sku) DO UPDATE
    SET name = EXCLUDED.name,
        category = EXCLUDED.category,
        price_cents = EXCLUDED.price_cents;

INSERT INTO inventory (sku, stock)
SELECT sku, (200 + (row_number() OVER (ORDER BY sku) * 37) % 300)::integer
FROM products
ON CONFLICT (sku) DO UPDATE
    SET stock = EXCLUDED.stock,
        updated_at = now();
