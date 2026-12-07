-- Proposed release configuration fixes. Review before applying to a production DB.
-- This file has NOT been executed against the production or original local DB.
BEGIN IMMEDIATE;
UPDATE newsletter_sources
SET url = 'https://9to5google.com/feed/'
WHERE name = '9to5Google'
  AND url IN ('https://9to5google.com', 'https://9to5google.com/');

-- Keep synthetic sources in isolated tests, outside the production active pool.
UPDATE newsletter_sources
SET status = 'disabled'
WHERE name = 'ActiveTest'
  AND url = 'https://active.example/feed'
  AND status = 'active';
COMMIT;
