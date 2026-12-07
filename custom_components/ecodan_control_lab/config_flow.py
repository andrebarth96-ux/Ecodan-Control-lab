"""One read-only recorder, configured through the Home Assistant UI."""
import re
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

DOMAIN = 'ecodan_control_lab'

class EcodanControlLabConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        states = self.hass.states.async_all('sensor')
        bridges = sorted(s.entity_id.removesuffix('bridge_status') for s in states if s.entity_id.endswith('_bridge_status') and 'ecodan' in s.entity_id)
        prefix = bridges[0] if len(bridges) == 1 else 'sensor.ecodan_ashp_'
        powers = [s.entity_id for s in states if s.entity_id.startswith('sensor.shellypmminig3_') and s.entity_id.endswith('_power')]
        if user_input is not None:
            prefix = user_input['prefix'].strip()
            if not re.fullmatch(r'sensor\.[a-z0-9_]+_', prefix):
                errors['prefix']='invalid_prefix'
            else:
                return self.async_create_entry(title='Ecodan Control Lab',data={'prefix':prefix,'power_entity':user_input.get('power_entity') or ''})
        fields = {vol.Required('prefix',default=prefix):str}
        key = vol.Optional('power_entity',description={'suggested_value':powers[0]}) if len(powers)==1 else vol.Optional('power_entity')
        fields[key] = selector.EntitySelector(selector.EntitySelectorConfig(domain='sensor', device_class='power'))
        return self.async_show_form(step_id='user',data_schema=vol.Schema(fields),errors=errors)
