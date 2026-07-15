-- Default event catalogue (was MESHLINK_EVENTS="meshlink-demo=MeshLink Demo").
insert into public.events (event_id, name)
values ('meshlink-demo', 'MeshLink Demo')
on conflict (event_id) do nothing;
