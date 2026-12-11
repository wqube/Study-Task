-- StudyTask: первоначальная схема PostgreSQL.

CREATE TABLE moodle_connection (
	id UUID NOT NULL,
	base_url VARCHAR(2000) NOT NULL,
	issuer VARCHAR(2000) NOT NULL,
	client_id VARCHAR(255) NOT NULL,
	deployment_id VARCHAR(255) NOT NULL,
	jwks_url VARCHAR(2000) NOT NULL,
	auth_url VARCHAR(2000) NOT NULL,
	ws_token_secret_ref VARCHAR(255) NOT NULL,
	status VARCHAR(20) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (issuer, client_id, deployment_id)
);

CREATE TABLE app_user (
	id UUID NOT NULL,
	connection_id UUID NOT NULL,
	subject VARCHAR(255) NOT NULL,
	moodle_user_id BIGINT,
	full_name VARCHAR(255) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (connection_id, subject),
	UNIQUE (connection_id, moodle_user_id),
	FOREIGN KEY(connection_id) REFERENCES moodle_connection (id)
);

CREATE INDEX ix_app_user_connection_id ON app_user (connection_id);

CREATE TABLE course (
	id UUID NOT NULL,
	connection_id UUID NOT NULL,
	moodle_course_id BIGINT NOT NULL,
	lti_context_id VARCHAR(255) NOT NULL,
	title VARCHAR(255) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (connection_id, moodle_course_id),
	UNIQUE (connection_id, lti_context_id),
	FOREIGN KEY(connection_id) REFERENCES moodle_connection (id)
);

CREATE INDEX ix_course_connection_id ON course (connection_id);

CREATE TABLE oidc_attempt (
	state VARCHAR(64) NOT NULL,
	connection_id UUID NOT NULL,
	nonce VARCHAR(64) NOT NULL,
	browser VARCHAR(64) NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (state),
	FOREIGN KEY(connection_id) REFERENCES moodle_connection (id)
);

CREATE TABLE admin_grant (
	connection_id UUID NOT NULL,
	user_id UUID NOT NULL,
	PRIMARY KEY (connection_id, user_id),
	FOREIGN KEY(connection_id) REFERENCES moodle_connection (id),
	FOREIGN KEY(user_id) REFERENCES app_user (id)
);

CREATE TABLE assignment (
	id UUID NOT NULL,
	course_id UUID NOT NULL,
	moodle_assignment_id BIGINT NOT NULL,
	title VARCHAR(255) NOT NULL,
	description TEXT NOT NULL,
	due_at TIMESTAMP WITH TIME ZONE,
	cutoff_at TIMESTAMP WITH TIME ZONE,
	team_submission BOOLEAN NOT NULL,
	grouping_id BIGINT,
	source_url VARCHAR(2000) NOT NULL,
	revision INTEGER NOT NULL,
	last_synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (course_id, moodle_assignment_id),
	CHECK (revision >= 1),
	FOREIGN KEY(course_id) REFERENCES course (id)
);

CREATE INDEX ix_assignment_course_id ON assignment (course_id);

CREATE TABLE course_member (
	course_id UUID NOT NULL,
	user_id UUID NOT NULL,
	role VARCHAR(20) NOT NULL,
	PRIMARY KEY (course_id, user_id),
	CHECK (role IN ('student', 'teacher')),
	FOREIGN KEY(course_id) REFERENCES course (id),
	FOREIGN KEY(user_id) REFERENCES app_user (id)
);

CREATE TABLE login_session (
	id VARCHAR(64) NOT NULL,
	user_id UUID NOT NULL,
	course_id UUID NOT NULL,
	csrf_token VARCHAR(64) NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES app_user (id),
	FOREIGN KEY(course_id) REFERENCES course (id)
);

CREATE TABLE team (
	id UUID NOT NULL,
	course_id UUID NOT NULL,
	moodle_group_id BIGINT NOT NULL,
	name VARCHAR(255) NOT NULL,
	coordinator_id UUID,
	PRIMARY KEY (id),
	UNIQUE (course_id, moodle_group_id),
	FOREIGN KEY(course_id) REFERENCES course (id),
	FOREIGN KEY(coordinator_id) REFERENCES app_user (id)
);

CREATE INDEX ix_team_course_id ON team (course_id);

CREATE TABLE assignment_team (
	assignment_id UUID NOT NULL,
	team_id UUID NOT NULL,
	PRIMARY KEY (assignment_id, team_id),
	FOREIGN KEY(assignment_id) REFERENCES assignment (id),
	FOREIGN KEY(team_id) REFERENCES team (id)
);

CREATE TABLE invitation (
	id UUID NOT NULL,
	team_id UUID NOT NULL,
	token_hash VARCHAR(64) NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	used_by_id UUID,
	PRIMARY KEY (id),
	FOREIGN KEY(team_id) REFERENCES team (id),
	UNIQUE (token_hash),
	FOREIGN KEY(used_by_id) REFERENCES app_user (id)
);

CREATE TABLE project (
	id UUID NOT NULL,
	assignment_id UUID NOT NULL,
	team_id UUID NOT NULL,
	reviewed_revision INTEGER NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (assignment_id, team_id),
	CHECK (reviewed_revision >= 0),
	FOREIGN KEY(assignment_id) REFERENCES assignment (id),
	FOREIGN KEY(team_id) REFERENCES team (id)
);

CREATE INDEX ix_project_assignment_id ON project (assignment_id);

CREATE INDEX ix_project_team_id ON project (team_id);

CREATE TABLE team_member (
	team_id UUID NOT NULL,
	moodle_user_id BIGINT NOT NULL,
	PRIMARY KEY (team_id, moodle_user_id),
	FOREIGN KEY(team_id) REFERENCES team (id)
);

CREATE TABLE requirement (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	code VARCHAR(20) NOT NULL,
	text TEXT NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (project_id, code),
	FOREIGN KEY(project_id) REFERENCES project (id) ON DELETE CASCADE
);

CREATE INDEX ix_requirement_project_id ON requirement (project_id);

CREATE TABLE task (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	number INTEGER NOT NULL,
	title VARCHAR(200) NOT NULL,
	description TEXT NOT NULL,
	assignee_id UUID,
	due_at TIMESTAMP WITH TIME ZONE,
	parent_id UUID,
	status VARCHAR(10) NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id),
	CHECK (status IN ('todo', 'doing', 'done')),
	UNIQUE (project_id, number),
	FOREIGN KEY(project_id) REFERENCES project (id) ON DELETE CASCADE,
	FOREIGN KEY(assignee_id) REFERENCES app_user (id),
	FOREIGN KEY(parent_id) REFERENCES task (id)
);

CREATE INDEX ix_task_project_id ON task (project_id);

CREATE TABLE requirement_task (
	requirement_id UUID NOT NULL,
	task_id UUID NOT NULL,
	PRIMARY KEY (requirement_id, task_id),
	FOREIGN KEY(requirement_id) REFERENCES requirement (id) ON DELETE CASCADE,
	FOREIGN KEY(task_id) REFERENCES task (id) ON DELETE CASCADE
);

CREATE INDEX ix_requirement_task_task_id ON requirement_task (task_id);

CREATE TABLE task_comment (
	id UUID NOT NULL,
	task_id UUID NOT NULL,
	author_id UUID NOT NULL,
	body TEXT NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(task_id) REFERENCES task (id) ON DELETE CASCADE,
	FOREIGN KEY(author_id) REFERENCES app_user (id)
);

CREATE INDEX ix_task_comment_task_id ON task_comment (task_id);

CREATE TABLE task_result_link (
	id UUID NOT NULL,
	task_id UUID NOT NULL,
	author_id UUID NOT NULL,
	url VARCHAR(2000) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(task_id) REFERENCES task (id) ON DELETE CASCADE,
	FOREIGN KEY(author_id) REFERENCES app_user (id)
);

CREATE INDEX ix_task_result_link_task_id ON task_result_link (task_id);
