-- Run in Supabase (safe to run again): SQL Editor > New query > paste > Run
create table if not exists cases (
  id bigint generated always as identity primary key,
  created_at text not null,
  submitted_by text not null,
  legal_name text,
  pan text,
  gstin text,
  account_number text,
  status text not null,
  reason text not null,
  form text not null,
  docs text not null,
  results text not null
);
create table if not exists events (
  id bigint generated always as identity primary key,
  case_id bigint not null references cases(id),
  at text not null,
  actor text not null,
  action text not null,
  detail text not null
);
alter table cases add column if not exists resolutions text not null default '{}';
alter table cases add column if not exists versions text not null default '[]';
create table if not exists files (
  id bigint generated always as identity primary key,
  case_id bigint not null references cases(id),
  version int not null,
  slot text not null,
  data text not null
);
-- Block the public key. The app uses the secret key, on the server only.
alter table cases enable row level security;
alter table events enable row level security;
alter table files enable row level security;
grant select, insert, update, delete on cases, events, files to service_role;
