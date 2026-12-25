"""Read only persisted project vocabulary. No legacy process or environment is needed."""
def routes(config):
    return {key:('video' if value=='spark' else value) for key,value in config.get('routes',{}).items()}
