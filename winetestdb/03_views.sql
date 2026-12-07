USE winetestdb;
-- Explicit SQL equivalents for this teaching model, NOT a general OWL reasoner.
CREATE SQL SECURITY INVOKER VIEW v_region_ancestors AS
WITH RECURSIVE region_tree AS (
 SELECT id AS descendant_id,id AS ancestor_id,0 AS depth FROM regions
 UNION ALL
 SELECT t.descendant_id,r.parent_region_id,t.depth+1 FROM region_tree t JOIN regions r ON r.id=t.ancestor_id WHERE r.parent_region_id IS NOT NULL
) SELECT descendant_id,ancestor_id,depth FROM region_tree;
CREATE SQL SECURITY INVOKER VIEW v_wine_regions_resolved AS
SELECT DISTINCT wr.wine_id,rt.ancestor_id AS region_id FROM wine_regions wr JOIN v_region_ancestors rt ON rt.descendant_id=wr.region_id;
CREATE SQL SECURITY INVOKER VIEW v_wine_details AS
SELECT w.*,p.name_zh AS winery_name,c.name_zh AS color_name,b.name_zh AS body_name,s.name_zh AS sugar_name
FROM wines w LEFT JOIN wineries p ON p.id=w.winery_id LEFT JOIN wine_colors c ON c.code=w.color_code
LEFT JOIN wine_bodies b ON b.code=w.body_code LEFT JOIN wine_sugars s ON s.code=w.sugar_code;
