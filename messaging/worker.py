from .main import RabbitMQMessagingConfig,ExchangeType
from .controllers.service_controller import service_main_controller
from icecream import ic
import asyncio

async def worker():
    from .msgqueue_consumers.activity_logs_msgqueue_consumer import activity_logs_consumer_handler

    # Exchanges
    exchanges = [
        {'name': 'activity_logs.exchange', 'exc_type': ExchangeType.TOPIC},
        {'name': 'utility.service.exchange', 'exc_type': ExchangeType.TOPIC}
    ]

    # Queues
    queues = [
        {'exc_name': 'activity_logs.exchange', 'q_name': 'activity_logs.queue', 'r_key': 'activity_logs.routing.key'},
        {'exc_name': 'utility.service.exchange', 'q_name': 'utility.service.queue', 'r_key': 'utility.service.routing.key'}
    ]

    # Consumers
    consumers = [
        {'q_name': 'activity_logs.queue', 'handler': activity_logs_consumer_handler},
        {'q_name': 'utility.service.queue', 'handler': service_main_controller}
    ]

    while True:
        rabbitmq_conn = None
        try:
            rabbitmq_conn = await RabbitMQMessagingConfig.get_rabbitmq_connection()
            rabbitmq_msg_obj = RabbitMQMessagingConfig(rabbitMQ_connection=rabbitmq_conn)

            for exchange in exchanges:
                await rabbitmq_msg_obj.create_exchange(name=exchange['name'], exchange_type=exchange['exc_type'])

            for queue in queues:
                await rabbitmq_msg_obj.create_queue(
                    exchange_name=queue['exc_name'],
                    queue_name=queue['q_name'],
                    routing_key=queue['r_key']
                )

            for consumer in consumers:
                await rabbitmq_msg_obj.consume_event(queue_name=consumer['q_name'], handler=consumer['handler'])

            await asyncio.Event().wait()
        except asyncio.CancelledError:
            if rabbitmq_conn and not rabbitmq_conn.is_closed:
                await rabbitmq_conn.close()
            break
        except Exception as e:
            ic(f"Utility RabbitMQ worker error (retrying in 5s): {e}")
            if rabbitmq_conn and not rabbitmq_conn.is_closed:
                try:
                    await rabbitmq_conn.close()
                except Exception:
                    pass
            await asyncio.sleep(5)
