"""Ecodan Control Lab: read-only local server component."""
import asyncio
import logging
import time
from datetime import timedelta
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers.event import async_track_time_interval
from .engine import Engine, IDS, CORE, norm, num

DOMAIN='ecodan_control_lab'
ENTITY='sensor.ecodan_control_lab_status'
_LOGGER=logging.getLogger(__name__)
RUNTIME='runtime'


async def async_setup(hass, config):
    """Register one admin-only export route; YAML is no longer required."""
    hass.data.setdefault(DOMAIN,{})
    if DOMAIN in config:
        _LOGGER.warning("Legacy YAML setup no longer starts the recorder. Add Ecodan Control Lab via Devices & Services and remove its old YAML key.")
    @websocket_api.require_admin
    @websocket_api.websocket_command({vol.Required('type'):'ecodan_control_lab/export',vol.Required('hours'):vol.All(int,vol.In([1,6]))})
    @websocket_api.async_response
    async def export(hass,connection,msg):
        runtime=hass.data.get(DOMAIN,{}).get(RUNTIME)
        if runtime is None:
            connection.send_error(msg['id'],'not_loaded','Control Lab is not configured'); return
        try: result=await hass.async_add_executor_job(runtime['engine'].export,time.time(),msg['hours'])
        except Exception:
            connection.send_error(msg['id'],'unknown_error','Control Lab export failed'); return
        connection.send_result(msg['id'],result)
    websocket_api.async_register_command(hass,export)
    return True

async def async_setup_entry(hass, entry):
    """Start the recorder even when the bridge is offline."""
    data=hass.data.setdefault(DOMAIN,{})
    if RUNTIME in data: return False
    ids=dict(IDS)
    prefix=entry.data.get('prefix','sensor.ecodan_ashp_')
    from .engine import PREFIX
    ids={key:prefix+eid[len(PREFIX):] if eid.startswith(PREFIX) else eid for key,eid in ids.items()}
    ids['power']=entry.data.get('power_entity','')
    engine=await hass.async_add_executor_job(Engine,hass.config.path('ecodan_control_lab.sqlite3'),ids)
    runtime={'engine':engine,'stopped':False,'done':asyncio.Event()}
    runtime['done'].set()
    data[RUNTIME]=runtime
    epoch=time.time(); was_online=False; busy=False; last_publish=0; summary={}; latest={}
    hass.states.async_set(ENTITY,'starting',{'friendly_name':'Ecodan Control Lab','icon':'mdi:chart-timeline-variant','version':'0.3.0','active_control':False})
    async def tick(now):
        nonlocal epoch,was_online,busy,last_publish,summary,latest
        if busy or runtime['stopped']: return
        busy=True; runtime['done'].clear()
        try:
            t=time.time(); bridge=hass.states.get(ids['bridge']); online=bridge is not None and norm(bridge.state)=='online'
            if online and not was_online: epoch=t
            was_online=online
            values={}; ages={}; stale=[]; units={}
            for key,entity in ids.items():
                st=hass.states.get(entity) if entity else None
                if st is None or norm(st.state) in ('','unknown','unavailable'):
                    values[key]=None; stale.append(key); continue
                n=num(st.state); values[key]=n if n is not None else st.state
                stamp=(getattr(st,'last_reported',None) or st.last_updated).timestamp(); ages[key]=round(t-stamp,1)
                units[key]=st.attributes.get('unit_of_measurement','')
                if key=='bridge': continue
                # Shelly is independent; all FTC channels require new reports after reconnect.
                if (key!='power' and (not online or stamp<epoch)) or not 0<=t-stamp<=180: stale.append(key)
            good=online and not any(k in stale for k in CORE) and all(num(values.get(k)) is not None for k in ('hz','flow','ret','target','buffer','rate'))
            good=good and 0<=values['hz']<=200 and 0<=values['rate']<=100 if good else False
            quality='recording' if good else 'waiting_fresh_data' if online else 'offline'
            sample={'t':t,'online':online,'valid':bool(good),'quality':quality,'v':values,'age_s':ages,'stale':stale,'units':units}
            result=await hass.async_add_executor_job(engine.process,sample)
            previous_quality=latest.get('quality'); latest=result
            if not runtime['stopped'] and (t-last_publish>=30 or previous_quality!=quality or result['new_events']):
                summary=await hass.async_add_executor_job(engine.summary,t)
                capabilities=[{'id':st.entity_id,'state':st.state,'unit':st.attributes.get('unit_of_measurement',''),'min':st.attributes.get('min'),'max':st.attributes.get('max')} for st in hass.states.async_all() if st.entity_id.startswith(tuple(d+'.'+prefix.split('.',1)[1] for d in ('number','climate','select','switch')))]
                if runtime['stopped']: return
                hass.states.async_set(ENTITY,quality,{'friendly_name':'Ecodan Control Lab','icon':'mdi:chart-timeline-variant','version':'0.3.0','active_control':False,'updated':t,**result,**summary,'stale':stale,'capabilities':capabilities})
                last_publish=t
        except Exception:
            _LOGGER.exception('Control Lab: sampling failed; original FTC control untouched')
            if not runtime['stopped']: hass.states.async_set(ENTITY,'error',{'friendly_name':'Ecodan Control Lab','active_control':False,'updated':time.time()})
        finally:
            busy=False; runtime['done'].set()
    runtime['cancel']=async_track_time_interval(hass,tick,timedelta(seconds=5))
    return True

async def async_unload_entry(hass,entry):
    """Stop sampling before allowing a reload; preserve local SQLite history."""
    data=hass.data.get(DOMAIN,{})
    runtime=data.get(RUNTIME)
    if runtime is not None:
        runtime['stopped']=True
        runtime['cancel']()
        await runtime['done'].wait()
        data.pop(RUNTIME,None)
    hass.states.async_remove(ENTITY)
    return True
