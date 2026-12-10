ALTER TABLE team ALTER COLUMN moodle_group_id DROP NOT NULL;
ALTER TABLE invitation ADD COLUMN project_id UUID REFERENCES project (id);
CREATE UNIQUE INDEX uq_project_assignment_key ON project (assignment_id, id);

CREATE TABLE project_member (
    assignment_id UUID NOT NULL,
    user_id UUID NOT NULL REFERENCES app_user (id),
    project_id UUID NOT NULL,
    PRIMARY KEY (assignment_id, user_id),
    FOREIGN KEY (assignment_id, project_id) REFERENCES project (assignment_id, id) ON DELETE CASCADE
);

CREATE INDEX ix_project_member_user_id ON project_member (user_id);
CREATE INDEX ix_project_member_project_id ON project_member (project_id);

-- Backfill confirmed access from the previous Moodle group rules.
WITH eligible AS (
    SELECT a.id AS assignment_id, t.id AS team_id, u.id AS user_id,
           count(*) OVER (PARTITION BY a.id, u.id) AS team_count
    FROM assignment_team AS at
    JOIN assignment AS a ON a.id = at.assignment_id
    JOIN course AS c ON c.id = a.course_id
    JOIN team AS t ON t.id = at.team_id AND t.course_id = c.id
    JOIN team_member AS tm ON tm.team_id = t.id
    JOIN app_user AS u ON u.connection_id = c.connection_id AND u.moodle_user_id = tm.moodle_user_id
    JOIN course_member AS cm ON cm.course_id = c.id AND cm.user_id = u.id AND cm.role = 'student'
)
INSERT INTO project_member (assignment_id, user_id, project_id)
SELECT e.assignment_id, e.user_id, p.id
FROM eligible AS e
JOIN project AS p ON p.assignment_id = e.assignment_id AND p.team_id = e.team_id
WHERE e.team_count = 1;

UPDATE invitation
SET project_id = (SELECT p.id FROM project AS p WHERE p.team_id = invitation.team_id)
WHERE (SELECT count(*) FROM project AS p WHERE p.team_id = invitation.team_id) = 1;
