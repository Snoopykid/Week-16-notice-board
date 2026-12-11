"""Idempotent collection validation, indexes and counter initialization."""
from pymongo.errors import CollectionInvalid, DuplicateKeyError


def initialize_database(db):
    comment = {'bsonType': 'object', 'required': ['id', 'author', 'body', 'created_at'],
               'properties': {'id': {'bsonType': 'objectId'},
                              'author': {'bsonType': 'string', 'maxLength': 40},
                              'body': {'bsonType': 'string', 'minLength': 1, 'maxLength': 500},
                              'created_at': {'bsonType': 'date'}}}
    post = {'bsonType': 'object',
            'required': ['_id', 'title', 'body', 'author', 'tags', 'created_at', 'revision', 'comments'],
            'properties': {'_id': {'bsonType': 'string', 'pattern': '^[1-9][0-9]{0,18}$'},
                           'title': {'bsonType': 'string', 'minLength': 1, 'maxLength': 120},
                           'body': {'bsonType': 'string', 'minLength': 1, 'maxLength': 4000},
                           'author': {'bsonType': 'string', 'maxLength': 40},
                           'tags': {'bsonType': 'array', 'maxItems': 8,
                                    'items': {'bsonType': 'string', 'minLength': 1, 'maxLength': 24}},
                           'created_at': {'bsonType': 'date'},
                           'revision': {'bsonType': ['int', 'long'], 'minimum': 1},
                           'comments': {'bsonType': 'array', 'maxItems': 100, 'items': comment}}}
    counter = {'bsonType': 'object', 'required': ['_id', 'seq'],
               'properties': {'_id': {'bsonType': 'string'},
                              'seq': {'bsonType': ['int', 'long'], 'minimum': 32}}}
    for name, schema in [('posts', post), ('counters', counter)]:
        validator = {'$jsonSchema': schema}
        try:
            db.create_collection(name, validator=validator)
        except CollectionInvalid:
            db.command('collMod', name, validator=validator)
    db.posts.create_index([('created_at', -1), ('_id', 1)])
    db.posts.create_index([('tags', 1), ('created_at', -1), ('_id', 1)])
    try:
        db.counters.update_one({'_id': 'posts'}, {'$setOnInsert': {'seq': 32}}, upsert=True)
    except DuplicateKeyError:
        if db.counters.find_one({'_id': 'posts'}) is None:
            raise
