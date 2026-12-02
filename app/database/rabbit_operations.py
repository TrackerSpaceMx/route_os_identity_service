from control.configuration import Config
import pika
import json


class RabbitOperations:
    def __init__(self):
        self.params = pika.ConnectionParameters(
            host=Config.RABBIT_HOST,
            port=Config.RABBIT_PORT,
            virtual_host="/",
            credentials=pika.PlainCredentials(
                Config.RABBIT_USER,
                Config.RABBIT_PASSWORD,
            ),
        )

    async def publish_event_in_queue(self, message, exchange):
        connection = None
        try:
            connection = pika.BlockingConnection(self.params)
            channel = connection.channel()
            channel.basic_publish(
                exchange=exchange,
                routing_key="",
                body=message,
            )
            print("Message published successfully in:", exchange)
        except Exception as err:
            print(f"Error publishing the message in {exchange}", err)
        finally:
            if connection and not connection.is_closed:
                connection.close()